import {expect, test} from "@playwright/test";

test("Caddy selects the large upload policy only for external portrait imports", async ({request}) => {
  const study = "/api/v1/research/studies/00000000-0000-4000-8000-000000000001";
  const header = "x-auvylen-upload-policy";
  const upload = await request.get(study + "/external-imports");
  expect(upload.headers()[header]).toBe("external-200MiB");
  const other = await request.get(study + "/photos");
  expect(other.headers()[header]).toBeUndefined();
});
