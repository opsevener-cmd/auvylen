import {NextRequest} from "next/server";
import {allowedApiPath, isExternalImport, requestBodyLimit} from "@/lib/api-proxy-policy";
import {getApiUrl} from "@/lib/environment";
import {proxyOrigin} from "@/lib/proxy-origin";

// Development same-origin proxy. Production Caddy routes /api directly to FastAPI.
// Explicit account and research routes only; no arbitrary URLs or operator routes.
async function proxy(request: NextRequest, context: {params: Promise<{path: string[]}>}) {
  const {path} = await context.params;
  const joined = path.join("/");
  if (!allowedApiPath(joined)) {
    return Response.json({detail: "Not found"}, {status: 404});
  }
  const origin = proxyOrigin(request.headers, request.method, process.env);
  if (!origin.allowed) {
    return Response.json({detail: "Request origin rejected"}, {
      status: 403, headers: {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    });
  }
  const headers = new Headers();
  for (const name of ["cookie", "content-type", "x-csrf-token", "x-upload-metadata", "idempotency-key"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  if (origin.origin !== null) headers.set("origin", origin.origin);
  try {
    const streamed = request.method === "POST" && isExternalImport(joined);
    let body: RequestInit["body"];
    if (streamed && request.body) {
      const limit = requestBodyLimit(joined);
      if (Number(request.headers.get("content-length")) > limit) {
        return Response.json({detail: "study_external_size"}, {status: 413});
      }
      // The API enforces the byte cap even on chunked requests. Stream through this
      // development proxy so a full batch does not have to fit in the web process.
      body = request.body;
    } else if (request.method === "POST") {
      const limit = requestBodyLimit(joined);
      const chunks: Uint8Array[] = [];
      let size = 0;
      const reader = request.body?.getReader();
      if (reader) {
        while (true) {
          const {done, value} = await reader.read();
          if (done) break;
          size += value.byteLength;
          if (size > limit) {
            await reader.cancel();
            return Response.json({detail: "Request too large"}, {status: 413});
          }
          chunks.push(value);
        }
      }
      const payload = new Uint8Array(size);
      let offset = 0;
      for (const chunk of chunks) {payload.set(chunk, offset); offset += chunk.byteLength;}
      body = payload;
    }
    const imageUpload = joined.startsWith("v1/research/preferences/datasets/") && joined.endsWith("/images");
    // Waits on Gemini, whose own timeout is 30 seconds by default.
    const photoCheck = /^v1\/photo-check\/(?:models\/[^/]+\/)?analyses$/.test(joined);
    const init: RequestInit & {duplex?: "half"} = {
      method: request.method, headers, cache: "no-store", body,
      signal: AbortSignal.timeout(streamed ? 300000 : imageUpload || photoCheck ? 125000 : 15000),
      redirect: "manual",
    };
    if (streamed && body) init.duplex = "half";
    const response = await fetch(new URL(`/api/${joined}${request.nextUrl.search}`, getApiUrl()), init);
    const outgoing = new Headers({"Content-Type": response.headers.get("content-type") ?? "application/json", "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"});
    if (joined.startsWith("v1/research/studies/") && response.headers.has("content-disposition")) outgoing.set("Content-Disposition", response.headers.get("content-disposition")!);
    for (const cookie of response.headers.getSetCookie()) outgoing.append("Set-Cookie", cookie);
    return new Response(response.body, {status: response.status, headers: outgoing});
  } catch {
    return Response.json({detail: "Service temporarily unavailable"}, {status: 503});
  }
}

export const GET = proxy;
export const POST = proxy;
