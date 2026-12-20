/**
 * Aviv Astra stable HTTPS gateway.
 *
 * Cloudflare Worker bindings:
 *   KV namespace: AVIV_ASTRA
 *   Secret:       ORIGIN_UPDATE_SECRET
 *
 * Root GET is a browser-friendly health check (proxied to /v1/health).
 * The only accepted upstreams are Cloudflare Quick Tunnel hostnames.
 */

const ORIGIN_KEY = "active_origin";
const ORIGIN_TTL_SECONDS = 7 * 24 * 60 * 60;

function corsHeaders() {
  return {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET,HEAD,POST,PUT,PATCH,DELETE,OPTIONS",
    "Access-Control-Allow-Headers": "Authorization,Content-Type,Accept,X-Requested-With",
    "Access-Control-Max-Age": "86400",
  };
}

function json(data, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      ...corsHeaders(),
      ...extraHeaders,
    },
  });
}

function constantTimeEqual(left, right) {
  const a = new TextEncoder().encode(left);
  const b = new TextEncoder().encode(right);
  if (a.length !== b.length) return false;
  let difference = 0;
  for (let i = 0; i < a.length; i++) difference |= a[i] ^ b[i];
  return difference === 0;
}

function validateOrigin(value) {
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    return null;
  }

  if (
    parsed.protocol !== "https:" ||
    !parsed.hostname.endsWith(".trycloudflare.com") ||
    parsed.username ||
    parsed.password ||
    parsed.port ||
    parsed.pathname !== "/" ||
    parsed.search ||
    parsed.hash
  ) {
    return null;
  }

  return parsed.origin;
}

async function updateOrigin(request, env) {
  if (request.method !== "POST") {
    return json({ ok: false, error: "Method not allowed" }, 405, { Allow: "POST" });
  }
  if (!env.AVIV_ASTRA || !env.ORIGIN_UPDATE_SECRET) {
    return json({ ok: false, error: "Worker is not configured" }, 503);
  }

  const authorization = request.headers.get("Authorization") || "";
  const supplied = authorization.startsWith("Bearer ") ? authorization.slice(7) : "";
  if (!constantTimeEqual(supplied, env.ORIGIN_UPDATE_SECRET)) {
    return json({ ok: false, error: "Unauthorized" }, 401);
  }

  let payload;
  try {
    const raw = await request.text();
    if (raw.length > 2048) return json({ ok: false, error: "Payload too large" }, 413);
    payload = JSON.parse(raw);
  } catch {
    return json({ ok: false, error: "Invalid JSON" }, 400);
  }

  const origin = validateOrigin(payload?.url);
  if (!origin) {
    return json({ ok: false, error: "Origin must be an HTTPS *.trycloudflare.com URL" }, 400);
  }

  await env.AVIV_ASTRA.put(ORIGIN_KEY, origin, {
    expirationTtl: ORIGIN_TTL_SECONDS,
  });

  return json({ ok: true, updated: true });
}

export default {
  async fetch(request, env) {
    const incoming = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders() });
    }

    if (incoming.pathname === "/_internal/origin") {
      return updateOrigin(request, env);
    }

    if (!env.AVIV_ASTRA) {
      return json({ ok: false, error: "KV binding AVIV_ASTRA is missing" }, 503);
    }

    const storedOrigin = await env.AVIV_ASTRA.get(ORIGIN_KEY);
    const origin = storedOrigin ? validateOrigin(storedOrigin) : null;
    if (!origin) {
      return json({
        ok: false,
        error: "API origin is not published yet. Start the Aviv Astra bot and wait for tunnel verification.",
      }, 503);
    }

    // Opening the Worker URL in a browser checks the real API health endpoint.
    const target = new URL(origin);
    target.pathname = incoming.pathname === "/" ? "/v1/health" : incoming.pathname;
    target.search = incoming.search;

    try {
      const initialRequest = new Request(target.toString(), request);
      const headers = new Headers(initialRequest.headers);
      headers.delete("host");
      headers.delete("cf-connecting-ip");
      headers.delete("cf-ray");
      headers.delete("cf-visitor");
      headers.set("X-Forwarded-Host", incoming.host);
      headers.set("X-Forwarded-Proto", "https");

      const upstreamRequest = new Request(initialRequest, { headers });
      const upstreamResponse = await fetch(upstreamRequest);
      const responseHeaders = new Headers(upstreamResponse.headers);
      for (const [key, value] of Object.entries(corsHeaders())) {
        responseHeaders.set(key, value);
      }
      responseHeaders.set("Cache-Control", "no-store");

      return new Response(upstreamResponse.body, {
        status: upstreamResponse.status,
        statusText: upstreamResponse.statusText,
        headers: responseHeaders,
      });
    } catch {
      return json({ ok: false, error: "The current API origin is unavailable" }, 502);
    }
  },
};
