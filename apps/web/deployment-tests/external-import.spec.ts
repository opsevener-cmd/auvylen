import {expect, test} from "@playwright/test";

const study = "/api/v1/research/studies/00000000-0000-4000-8000-000000000001";
const header = "x-auvylen-upload-policy";

test("Caddy selects the large upload policy only for external portrait imports", async ({request}) => {
  const upload = await request.get(study + "/external-imports");
  expect(upload.headers()[header]).toBe("external-200MiB");
  const other = await request.get(study + "/photos");
  expect(other.headers()[header]).toBeUndefined();
});

// GET only shows the header matcher. This POSTs a body the size of the Test1 v3 package
// (about 6.1 MB, far above the 1 MB default) without cookies or Origin: no data can be
// stored, and FastAPI must answer the refusal itself, after reading the whole body.
test("a 6.1 MB external import POST reaches FastAPI through Caddy", async ({request}) => {
  const filler = Buffer.alloc(6_100_000, 0x41);
  const response = await request.post(study + "/external-imports", {
    multipart: {
      review: JSON.stringify({review_reference: "deployment-transport-check", rights_confirmed: true}),
      archive: {name: "transport-check.zip", mimeType: "application/zip", buffer: filler},
    },
    timeout: 120_000,
  });
  // 413 without a request ID would be Caddy's size limit; 502/504 a proxy failure.
  expect(response.status()).toBe(403);
  expect(response.headers()["x-request-id"]).toBeTruthy();
  expect(response.headers()[header]).toBe("external-200MiB");
  expect(["Request origin rejected", "CSRF validation failed"]).toContain((await response.json()).detail);
  const preflight = await request.post(study + "/external-imports/preflight", {data: {}});
  expect(preflight.status()).toBe(403);
  expect(preflight.headers()["x-request-id"]).toBeTruthy();
});
