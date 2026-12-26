import {test, expect, type APIRequestContext} from "@playwright/test";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";
import path from "node:path";

test.skip(process.env.E2E_STUDY_FIXTURES !== "true", "Requires the disposable SQLite study-fixture server");
const origin = "http://127.0.0.1:3148";
const base = "/api/v1/research/studies";
const password = "synthetic-study-fixture-password-only";
const command = () => ({idempotency_key: crypto.randomUUID()});
async function post(api: APIRequestContext, endpoint: string, data: object) {
  const csrf = await (await api.get("/api/v1/auth/csrf")).json();
  return api.post(endpoint,{data,headers:{Origin:origin,"X-CSRF-Token":csrf.csrf_token}});
}
async function login(api: APIRequestContext, name: string) {
  const response = await post(api,"/api/v1/auth/login",{login_identifier:name,password});
  expect(response.status()).toBe(200);
}

// A generated colour pattern, never a private photograph or a synthetic model score.
const image = (seed = 714) => Buffer.from(execFileSync("uv",["run","python","-c","import base64, random, sys; from PIL import Image; from io import BytesIO; i=Image.frombytes('RGB',(768,768),random.Random(int(sys.argv[1])).randbytes(768*768*3)); o=BytesIO(); i.save(o,'PNG'); print(base64.b64encode(o.getvalue()).decode())",String(seed)],{cwd:path.resolve(__dirname,"../../.."),encoding:"utf8",maxBuffer:4*1024*1024}).trim(),"base64");

test("real browser/API study workflow: consent, verification, upload, independent votes, export and removal", async ({page,browser}) => {
  test.setTimeout(120000);
  const errors: string[]=[];page.on("pageerror", e=>errors.push(e.message));
  await login(page.request,"owner_god");
  await page.goto("/research/studies");
  await page.getByText("Create an Owner-managed study",{exact:true}).click();
  await page.getByLabel("Study title",{exact:true}).fill("Phase 7A authorized fixture");
  await page.getByRole("button",{name:"Create study draft",exact:true}).click();
  await expect(page.getByRole("heading",{name:"Phase 7A authorized fixture",exact:true})).toBeVisible();
  const study=new URL(page.url()).searchParams.get("study")!;
  await page.getByText("Publish a new consent version",{exact:true}).click();
  await page.getByLabel("Removal contact and operator · English",{exact:true}).fill("Test operator, no real contact");
  await page.getByLabel("Removal contact and operator · 简体中文",{exact:true}).fill("测试负责人，不进行真实联系");
  await page.getByLabel("Rights review reference",{exact:true}).fill("authorized-generated-fixtures-v1");
  await page.getByRole("button",{name:"Publish immutable consent version",exact:true}).click();
  await expect(page.getByText("Read the exact consent version: 1",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Open collection",exact:true}).click();
  await expect(page.getByText("Study action saved.",{exact:true})).toBeVisible();
  // The Owner can rate straight away, without a separate verification step.
  await page.getByRole("button",{name:"Rate portraits as Owner",exact:true}).click();
  await expect(page.getByText("You can now rate portraits in this study.",{exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Get a portrait to rate",exact:true})).toBeVisible();
  const contributorContext=await browser.newContext({baseURL:origin,viewport:{width:390,height:844},reducedMotion:"reduce"});
  const contributor=await contributorContext.newPage();
  await login(contributor.request,"study-fixture-contributor");
  await contributor.goto("/research/studies");
  // Open enrollment: no invitation code, the open study is listed for every signed-in user.
  await contributor.getByRole("button",{name:"Phase 7A authorized fixture · Collecting",exact:true}).click();
  await expect(contributor.getByRole("heading",{name:"Phase 7A authorized fixture",exact:true})).toBeVisible();
  await contributor.getByRole("button",{name:"中文",exact:true}).click();
  await contributor.getByLabel("我确认已年满 18 周岁。",{exact:true}).check();
  await contributor.getByLabel("我已阅读并理解本版本，且自愿参与。",{exact:true}).check();
  await contributor.getByLabel("我授权本同意书版本中所述的处理、人工评分、模型训练及用途，包括其中说明的任何商业用途。我不授权公开展示。",{exact:true}).check();
  await contributor.getByLabel("我确认这是已获授权的测试流程，不进行真实参与者采集。",{exact:true}).check();
  await contributor.getByRole("button",{name:"同意本版本",exact:true}).click();
  await expect(contributor.getByRole("button",{name:"下载我的同意回执"})).toBeVisible();
  const data=await (await page.request.get(`${base}/${study}`)).json();
  const member=data.members.find((m:{role:string})=>m.role==="contributor");
  expect((await post(page.request,`${base}/${study}/members/${member.id}/review`,{...command(),approved:true,verification_reference:"fixture-browser-independent-subject"})).status()).toBe(200);
  await contributor.getByRole("button",{name:"刷新研究状态",exact:true}).click();
  const fixtureImage=image();expect(fixtureImage.byteLength).toBeGreaterThan(1024*1024);
  await contributor.getByLabel("您本人的成人肖像",{exact:true}).setInputFiles({name:"authorized-generated-fixture.png",mimeType:"image/png",buffer:fixtureImage});
  await contributor.getByLabel("这是我本人的成人肖像，或测试研究中已获授权的生成素材。我拥有必要的照片使用权。",{exact:true}).check();
  const uploadButton=contributor.getByRole("button",{name:"上传肖像并等待审核",exact:true});
  // Fail before transmission, then retry the same file/key; never fabricate a saved response.
  await contributor.route(`**/studies/${study}/photos`,route=>route.fulfill({status:503,body:JSON.stringify({detail:"untrusted private failure text"}),contentType:"application/json"}),{times:1});
  await uploadButton.click();
  await expect(contributor.locator("p[role=alert]")).toContainText("服务暂时不可用");
  await expect(uploadButton).toBeEnabled();
  let release:()=>void=()=>{};const gate=new Promise<void>(resolve=>{release=resolve;});
  await contributor.route(`**/studies/${study}/photos`,async route=>{const response=await route.fetch();await gate;await route.fulfill({response});},{times:1});
  await uploadButton.click();
  await expect(uploadButton).toBeDisabled();
  await expect(contributor.getByText("肖像已私密保存，正在等待人工审核。",{exact:true})).toHaveCount(0);
  release();
  await expect(contributor.getByText("肖像已私密保存，正在等待人工审核。",{exact:true}).first()).toBeVisible();
  await page.getByRole("button",{name:"Refresh study status",exact:true}).click();
  await page.getByRole("button",{name:"Approve portrait",exact:true}).click();
  await expect(page.getByText("Portrait approved",{exact:false})).toBeVisible();
  const aiPanel = page.getByRole("region", {name: "Upload AI scores"});
  const inventoryResponse = await page.request.get(`${base}/${study}/ai-annotations/photos`);
  expect(inventoryResponse.status()).toBe(200);
  const inventory = await inventoryResponse.json();
  expect(inventory).toHaveLength(1);
  await aiPanel.getByLabel("AI score file (JSON, 1–250 scores)").setInputFiles({
    name: "generated-fixture-scores.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify([{
      photo_id: inventory[0].photo_id, rater_id: "fixture-agent",
      model_version: "fixture-model-v1", protocol_version: "fixture-rubric-v1", score: 4,
    }])),
  });
  await aiPanel.getByLabel("Reviewed consent hashes, one per line").fill(inventory[0].consent_sha256);
  await aiPanel.getByLabel("Private rights review reference").fill("authorized-generated-fixtures-v1");
  await aiPanel.getByRole("checkbox").check();
  await aiPanel.getByRole("button", {name: "Import AI scores", exact: true}).click();
  await expect(aiPanel.getByRole("status")).toHaveText("1 scores accepted · 1 new scores saved");
  const humanPanel = page.getByRole("region", {name: "Import external human ratings"});
  expect(await contributor.getByRole("region", {name: "Import external human ratings"}).count()).toBe(0);
  await humanPanel.getByLabel("External human rating file (JSON, 1–500 rows)").setInputFiles({
    name: "generated-human-fixture.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify([
      {photo_id: inventory[0].photo_id, rater_code: "H1", score: 6, scale: "1-7"},
      {photo_id: inventory[0].photo_id, rater_code: "H2", score: 9, scale: "1-7"},
    ])),
  });
  await humanPanel.getByLabel("Private rights review reference").fill("generated-fixture-review");
  await humanPanel.getByRole("checkbox").nth(0).check();
  await expect(humanPanel.getByRole("button", {name: "Import external human ratings"})).toBeDisabled();
  await humanPanel.getByRole("checkbox").nth(1).check();
  await humanPanel.getByRole("button", {name: "Import external human ratings"}).click();
  await expect(humanPanel.getByRole("status")).toContainText("1 imported · 0 updated · 1 rejected");
  await expect(humanPanel.getByRole("status")).toContainText("Row 2: Score must be a number within the declared scale.");
  const updatedView = await (await page.request.get(`${base}/${study}`)).json();
  expect(updatedView.rating_count).toBe(0);
  expect(updatedView.external_human_rating_count).toBe(1);
  expect(updatedView.ai_rating_count).toBe(1);
  const externalPanel = page.getByRole("region", {name: "Import external dataset portraits"});
  const jpg = Buffer.from(execFileSync("uv", ["run", "python", "-c",
    "from PIL import Image; import sys; Image.new('RGB',(224,224),(25,80,120)).save(sys.stdout.buffer,'JPEG')",
  ], {cwd:path.resolve(__dirname,"../../..")}));
  await externalPanel.getByLabel("ZIP or JPG portraits").setInputFiles({
    name: "generated-external.jpg", mimeType: "image/jpeg", buffer: jpg,
  });
  await externalPanel.getByLabel("Manifest CSV or JSON").setInputFiles({
    name: "manifest.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify([{
      filename: "generated-external.jpg", dataset: "Fixture Dataset", subject_id: "example",
      age: 26, sex: "unspecified", source_url: "https://example.invalid/",
      licence: "generated fixture terms", attribution: "generated colour fixture",
      consent_scope_status: "external_research_allowed",
      sha256: createHash("sha256").update(jpg).digest("hex"), external_labels: {crowd_mean: 3},
    }])),
  });
  await externalPanel.getByLabel("Private rights review reference").fill("generated-fixture-review");
  await externalPanel.getByRole("checkbox").check();
  await page.route("**/external-imports", route => route.abort("failed"), {times: 1});
  await externalPanel.getByRole("button", {name: "Import reviewed portraits"}).click();
  await expect(page.getByText(/The connection closed before the server answered \(no HTTP status\)/)).toBeVisible();
  await externalPanel.getByRole("button", {name: "Import reviewed portraits"}).click();
  await expect(externalPanel.getByRole("status")).toHaveText("1 imported · 0 already present · 0 rejected");
  const mapping = page.waitForEvent("download");
  await externalPanel.getByRole("button", {name: "Download filename to photo ID mapping"}).click();
  expect((await mapping).suggestedFilename()).toMatch(/^external-portrait-map-/);
  for(let i=0;i<3;i++) {
    const context=await browser.newContext({baseURL:origin});
    await login(context.request,`study-fixture-rater-${i}`);
    const view=await (await context.request.get(`${base}/${study}`)).json();
    const joined=await (await post(context.request,`${base}/join`,{study_id:study,role:"rater",consent_id:view.consent.id,consent_sha256:view.consent.sha256,adult_confirmed:true,voluntary:true,understood:true,research_permission:true,fixture_confirmed:true})).json();
    expect((await post(page.request,`${base}/${study}/members/${joined.member_id}/review`,{...command(),approved:true,verification_reference:`fixture-browser-rater-${i}`})).status()).toBe(200);
    const rater=await context.newPage();
    await rater.goto(`/research/studies?study=${study}`);
    await rater.getByRole("button",{name:"Get a portrait to rate",exact:true}).click();
    await expect(rater.getByRole("img",{name:"Private study portrait",exact:true})).toBeVisible();
    await rater.getByRole("radio",{name:`Rating ${3+i}`,exact:true}).check();
    await expect(rater.getByRole("button",{name:"Save rating and continue",exact:true})).toBeEnabled({timeout:10000});
    await rater.getByRole("button",{name:"Save rating and continue",exact:true}).click();
    await expect(rater.getByText("There are no eligible portraits right now. Staff may still be reviewing submissions.",{exact:true})).toBeVisible();
    await context.close();
  }
  await page.getByRole("button",{name:"Refresh study status",exact:true}).click();
  await page.getByRole("button",{name:"Close collection",exact:true}).click();
  await page.getByLabel("Include a research CSV with human and AI scores labelled by source.").check();
  await page.getByLabel("Include external research portraits and source labels.").check();
  await page.getByRole("button",{name:"Create private development export",exact:true}).click();
  await expect(page.getByRole("button",{name:"Download verified private archive",exact:true})).toBeVisible();
  const archive=page.waitForEvent("download");await page.getByRole("button",{name:"Download verified private archive",exact:true}).click();
  expect((await archive).suggestedFilename()).toMatch(/^auvylen-development-/);
  // A screenshot of empty-state consent controls only: hide invitation and private fixture image.
  await contributor.getByRole("button",{name:"English",exact:true}).click();
  contributor.once("dialog",dialog=>dialog.accept());
  await contributor.getByRole("button",{name:"Withdraw and delete my study data",exact:true}).click();
  await expect(contributor.getByText("Participation withdrawn. Your portraits and ratings were removed and exports revoked.",{exact:true})).toBeVisible();
  expect(await contributor.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await expect(contributor.getByRole("button",{name:"Download my consent receipts",exact:true})).toBeEnabled();
  await contributor.evaluate(()=>{if(document.activeElement instanceof HTMLElement) document.activeElement.blur();window.scrollTo({top:0,behavior:"instant"});});
  if(process.env.AUVYLEN_STUDY_VISUAL_DIR) await contributor.screenshot({path:path.join(process.env.AUVYLEN_STUDY_VISUAL_DIR,"study-withdrawal-en-mobile.png"),fullPage:true,animations:"disabled"});
  await contributor.getByRole("button",{name:"中文",exact:true}).click();
  await contributor.evaluate(()=>{if(document.activeElement instanceof HTMLElement) document.activeElement.blur();window.scrollTo({top:0,behavior:"instant"});});
  if(process.env.AUVYLEN_STUDY_VISUAL_DIR) {
    await contributor.screenshot({path:path.join(process.env.AUVYLEN_STUDY_VISUAL_DIR,"study-withdrawal-zh-mobile.png"),fullPage:true,animations:"disabled"});
    await contributor.setViewportSize({width:1440,height:1000});
    await contributor.getByRole("button",{name:"English",exact:true}).click();
    await contributor.evaluate(()=>{if(document.activeElement instanceof HTMLElement) document.activeElement.blur();window.scrollTo({top:0,behavior:"instant"});});
    await contributor.screenshot({path:path.join(process.env.AUVYLEN_STUDY_VISUAL_DIR,"study-withdrawal-en-desktop.png"),fullPage:true,animations:"disabled"});
  }
  expect(errors).toEqual([]);
  await contributorContext.close();
});

test("a new consent version requires fresh checkbox confirmations",async({page,browser})=>{
  test.setTimeout(60000);
  await login(page.request,"owner_god");
  const created=await post(page.request,base,{...command(),title:"Consent version fixture"});
  expect(created.status()).toBe(201);
  const id=(await created.json()).id;
  const terms={text_en:"Authorized generated fixture research, voluntary adults and independent 1–5 ratings. No real collection. Research only; no public display or consumer use. Withdrawal removes data and revokes exports.",text_zh:"这是已获授权的生成素材测试研究，不进行真实参与者采集。仅用于自愿成人研究评分，不公开展示或提供消费者评分。参与者可撤回并删除照片与评分，撤销导出。",contact_en:"Fixture contact only",contact_zh:"测试负责人",rights_reference:"generated-fixtures-only"};
  expect((await post(page.request,`${base}/${id}/consent`,{...command(),...terms})).status()).toBe(200);
  expect((await post(page.request,`${base}/${id}/action`,{...command(),action:"open",reason:"Generated version fixture"})).status()).toBe(200);
  const context=await browser.newContext({baseURL:origin,reducedMotion:"reduce"});
  await login(context.request,"study-fixture-contributor");
  const participant=await context.newPage();
  await participant.goto("/research/studies");
  await participant.getByRole("button",{name:"Consent version fixture · Collecting",exact:true}).click();
  await expect(participant.getByRole("checkbox")).toHaveCount(4);
  for(const checkbox of await participant.getByRole("checkbox").all()) await checkbox.check();
  await participant.getByRole("button",{name:"Accept this consent version",exact:true}).click();
  await expect(participant.getByRole("button",{name:"Download my consent receipts",exact:true})).toBeVisible();
  expect((await post(page.request,`${base}/${id}/consent`,{...command(),...terms,text_en:terms.text_en+" Version two.",text_zh:terms.text_zh+" 第二版。"})).status()).toBe(200);
  expect((await post(page.request,`${base}/${id}/action`,{...command(),action:"open",reason:"Reviewed fixture version two"})).status()).toBe(200);
  await participant.getByRole("button",{name:"Refresh study status",exact:true}).click();
  // The new version opens by itself, and keeps the participant's existing role.
  await expect(participant.getByText("Read the exact consent version: 2",{exact:true})).toBeVisible();
  await expect(participant.getByText("The consent changed. Read the new version below and accept it again to continue. You can also withdraw.",{exact:true})).toBeVisible();
  await expect(participant.getByText("Participation role: contributor",{exact:true})).toBeVisible();
  const checkboxes=participant.getByRole("checkbox");
  await expect(checkboxes).toHaveCount(4);
  for(const checkbox of await checkboxes.all()) await expect(checkbox).not.toBeChecked();
  await expect(participant.getByRole("button",{name:"Accept this consent version",exact:true})).toBeDisabled();
  await context.close();
});


test("real browser/proxy native preview transport: private queue, withholding, history and deletion",async({page,browser})=>{
  test.setTimeout(60000);
  // No page.route mocks: the real proxy, auth, upload decoder, storage, queue and
  // result validation run. Only model execution in the isolated test server is a
  // withheld-result fixture; this test is NOT trained-model inference evidence.
  await login(page.request,"owner_god");
  await page.goto("/research/native-preview");
  await expect(page.getByText("TRANSPORT FIXTURE — NO MODEL INFERENCE",{exact:true})).toBeVisible();
  await page.getByLabel("Authorized adult portrait",{exact:true}).setInputFiles({name:"generated-native-transport.png",mimeType:"image/png",buffer:image()});
  await page.getByRole("checkbox").check();
  const saved=page.waitForResponse(r=>r.url().endsWith("/native-preview/jobs")&&r.request().method()==="POST");
  await page.getByRole("button",{name:"Run private native preview",exact:true}).click();
  const response=await saved;expect(response.status()).toBe(202);
  expect(response.headers()["cache-control"]).toBe("private, no-store");
  const id=(await response.json()).id;
  await expect(page.getByText("No score for this image",{exact:true})).toBeVisible({timeout:15000});
  await expect(page.locator(".score-hero")).toHaveCount(0);
  await expect(page.locator(".native-history-list li")).toHaveCount(1);
  await page.getByRole("button",{name:"中文",exact:true}).click();
  await expect(page.getByRole("heading",{name:"Auvylen 原生模型研究预览",exact:true})).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.getByRole("button",{name:"English",exact:true}).click();
  await page.getByRole("button",{name:"Delete this preview now",exact:true}).click();
  await expect(page.getByText("Preview deleted. Its image and result were removed.",{exact:true})).toBeVisible();
  await expect(page.locator(".native-history-list li")).toHaveCount(0);
  expect((await page.request.get(`/api/v1/research/native-preview/jobs/${id}`)).status()).toBe(404);
  const other=await browser.newContext({baseURL:origin});
  await login(other.request,"study-fixture-rater-0");
  expect((await other.request.get("/api/v1/research/native-preview/status")).status()).toBe(403);
  expect((await other.request.get(`/api/v1/research/native-preview/jobs/${id}`)).status()).toBe(403);
  await other.close();
});

// Generated colour JPEGs in the v3 flat layout (47 JPGs + manifest.csv, ~6.1 MB), never real portraits.
const v3Package = () => execFileSync("uv",["run","python","-c",
  "import sys; sys.path.insert(0,'services/api/tests'); from test_external_import_transport import v3_package; sys.stdout.buffer.write(v3_package())",
],{cwd:path.resolve(__dirname,"../../.."),maxBuffer:32*1024*1024});
const counts = async (api: APIRequestContext, study: string) => {
  const view = await (await api.get(`${base}/${study}`)).json();
  return [view.photo_count, view.rating_count];
};

test("external import after a stale Owner sign-in: confirm, import 47, replay, and visible failures", async ({page}) => {
  test.setTimeout(180000);
  const errors: string[]=[];page.on("pageerror", e=>errors.push(e.message));
  await login(page.request,"owner_god");
  const created=await (await post(page.request,base,{...command(),title:"External import transport fixture",partition:"development",custodian_public_id:null,fixture_only:true})).json();
  const study=created.id as string;
  expect((await post(page.request,`${base}/${study}/consent`,{...command(),text_en:"Generated fixture consent for automated browser tests only. ".repeat(3),text_zh:"仅用于自动化浏览器测试的生成夹具同意书，不收集真实参与者数据。".repeat(2),contact_en:"Test operator, no real contact",contact_zh:"测试负责人，不进行真实联系",rights_reference:"authorized-generated-fixtures-v1"})).status()).toBe(200);
  expect((await post(page.request,`${base}/${study}/action`,{...command(),action:"open",reason:"Study operator action"})).status()).toBe(200);
  const before=await counts(page.request,study);
  await page.goto(`/research/studies?study=${study}`);
  const panel=page.getByRole("region",{name:"Import external dataset portraits"});
  await panel.getByLabel("ZIP or JPG portraits").setInputFiles({name:"auvylen-external-import-47-v3-flat.zip",mimeType:"application/zip",buffer:v3Package()});
  await panel.getByLabel("Private rights review reference").fill("EXT47-V3-FIXTURE-RESEARCH-ONLY");
  await panel.getByRole("checkbox").check();
  // The sign-in older than the fresh-Owner window, as on the VPS.
  expect((await page.request.post("http://127.0.0.1:8148/__fixture/stale-sign-ins")).status()).toBe(200);
  const uploads: string[]=[];
  page.on("request", r=>{if (r.method()==="POST" && r.url().endsWith("/external-imports")) uploads.push(r.url());});
  await panel.getByRole("button",{name:"Import reviewed portraits"}).click();
  // The prompt appears next to the import panel, not only at the top of the page.
  await expect(panel.getByRole("heading",{name:"Confirm it's you"})).toBeVisible();
  await expect(panel.getByRole("heading",{name:"Confirm it's you"})).toBeInViewport();
  await panel.getByLabel("Password").fill(password);
  await panel.getByRole("button",{name:"Confirm and continue"}).click();
  await expect(panel.getByRole("status").filter({hasText:"imported"})).toHaveText("47 imported · 0 already present · 0 rejected",{timeout:60000});
  expect(uploads.length).toBe(1);
  expect(await counts(page.request,study)).toEqual([before[0]+47,before[1]]);
  const download=page.waitForEvent("download");
  await panel.getByRole("button",{name:"Download filename to photo ID mapping"}).click();
  const mapping=JSON.parse(await (await (await download).createReadStream()).toArray().then(parts=>Buffer.concat(parts).toString()));
  expect(new Set(mapping.rows.map((row: {photo_id: string})=>row.photo_id)).size).toBe(47);
  await panel.getByRole("button",{name:"Import reviewed portraits"}).click();
  await expect(panel.getByRole("status").filter({hasText:"imported"})).toHaveText("0 imported · 47 already present · 0 rejected",{timeout:60000});
  expect(await counts(page.request,study)).toEqual([before[0]+47,before[1]]);
  // Every failure shape renders in the panel; none returns silently to the enabled form.
  const failures: [string, (route: import("@playwright/test").Route)=>Promise<void>, RegExp][] = [
    ["no HTTP status", route=>route.abort("connectionreset"), /no HTTP status/],
    ["HTTP 502 from the proxy", route=>route.fulfill({status:502,body:"Bad gateway"}), /HTTP 502, answered by the proxy, not the API/],
    ["HTTP 500 with request ID", route=>route.fulfill({status:500,headers:{"x-request-id":"fixture-request-1"},body:"{}"}), /HTTP 500, API request ID fixture-request-1/],
    ["invalid receipt", route=>route.fulfill({status:200,contentType:"application/json",body:"{\"unexpected\":true}"}), /invalid import receipt/],
  ];
  const importButton = panel.getByRole("button",{name:"Import reviewed portraits"});
  // Full-size real uploads and replay are covered above. Keep intercepted POSTs
  // small so the browser does not need to buffer a 6 MB body for every fault.
  const faultZip = execFileSync("uv", ["run", "python", "-c",
    "import io,sys,zipfile; b=io.BytesIO(); z=zipfile.ZipFile(b,'w'); z.writestr('manifest.csv','filename,photo_key'); z.close(); sys.stdout.buffer.write(b.getvalue())",
  ], {cwd:path.resolve(__dirname,"../../..")});
  await expect(importButton).toBeEnabled({timeout: 30000});
  await panel.getByLabel("ZIP or JPG portraits").setInputFiles({
    name:"transport-errors.zip", mimeType:"application/zip", buffer:faultZip,
  });
  for (const [scenario, handler, message] of failures) {
    await test.step(scenario, async () => {
      // The receipt/alert renders before the parent finishes refreshing the study.
      // Wait for the previous action to unlock before observing this attempt's GET.
      await expect(importButton).toBeEnabled({timeout: 30000});
      const path = `${base}/${study}`;
      const intercepted = `${path}/external-imports`;
      let attempts = 0;
      await page.route(url => url.pathname === intercepted, async route => {
        expect(route.request().method()).toBe("POST");
        attempts++;
        await handler(route);
      }, {times:1});
      // Check the visible failure separately from the refresh. A handled error
      // must unlock the parent fieldset and leave the persisted counts unchanged.
      const [refreshed] = await Promise.all([
        page.waitForResponse(response => attempts === 1 &&
          response.request().method() === "GET" && new URL(response.url()).pathname === path),
        (async () => {
          await importButton.click();
          await expect(panel.getByRole("alert")).toHaveText(message, {timeout: 15000});
          expect(attempts).toBe(1);
          await expect(importButton).toBeEnabled({timeout: 15000});
        })(),
      ]);
      expect(refreshed.ok()).toBe(true);
      expect(await refreshed.json()).toMatchObject({photo_count: before[0]+47, rating_count: before[1]});
    });
  }
  expect(errors).toEqual([]);
});

test("holdout campaign: custodian guidance, independent joining, private progress and sealing", async ({page, browser}) => {
  test.setTimeout(120000);
  const open = async (name: string) => {
    const context = await browser.newContext({baseURL: origin, viewport: {width: 390, height: 844}, reducedMotion: "reduce"});
    await login(context.request, name);
    return context;
  };
  // Separate fixture accounts: people cannot move between development and holdout studies.
  const keeper = await open("study-fixture-custodian");
  const keeperId = (await (await keeper.request.get("/api/v1/auth/me")).json()).user.public_user_id as string;
  await login(page.request, "owner_god");
  await page.goto("/research/studies");
  await page.getByText("Create an Owner-managed study", {exact: true}).click();
  await page.getByLabel("Study title", {exact: true}).fill("Holdout rehearsal fixture");
  await page.getByRole("combobox", {name: "Research partition"}).selectOption("holdout");
  await page.getByLabel("Independent custodian public account ID", {exact: true}).fill(keeperId);
  await page.getByLabel("Portrait retention in days (1–90)", {exact: true}).fill("90");
  await page.getByRole("button", {name: "Create study draft", exact: true}).click();
  await expect(page.getByRole("heading", {name: "Holdout rehearsal fixture", exact: true})).toBeVisible();
  await expect(page.getByText("Retention: 90 days", {exact: false})).toBeVisible();
  const study = new URL(page.url()).searchParams.get("study")!;
  await page.getByText("Publish a new consent version", {exact: true}).click();
  await expect(page.getByRole("textbox", {name: "Consent text · English"})).toHaveValue(/not used to train the model/);
  await page.getByLabel("Removal contact and operator · English", {exact: true}).fill("Test operator, no real contact");
  await page.getByLabel("Removal contact and operator · 简体中文", {exact: true}).fill("测试负责人，不进行真实联系");
  await page.getByLabel("Rights review reference", {exact: true}).fill("authorized-generated-fixtures-v1");
  await page.getByRole("button", {name: "Publish immutable consent version", exact: true}).click();
  await expect(page.getByText("Next: ask the custodian to sign in, open this study and accept the consent. Collection cannot open before that.", {exact: true})).toBeVisible();

  const custodian = await keeper.newPage();
  await custodian.goto(`/research/studies?study=${study}`);
  await expect(custodian.getByText("Participation role: custodian", {exact: true})).toBeVisible();
  for (const box of await custodian.getByRole("checkbox").all()) await box.check();
  await custodian.getByRole("button", {name: "Accept this consent version", exact: true}).click();
  // The plan is fixed before the first portrait. Opaque test digests, not a real candidate.
  await expect(custodian.getByText("Next: register the evaluation plan below. This must happen before the first portrait is uploaded.", {exact: true})).toBeVisible();
  custodian.on("dialog", dialog => void dialog.accept());
  await custodian.getByLabel("Plan SHA-256", {exact: true}).fill("a".repeat(64));
  await custodian.getByLabel("Candidate manifest SHA-256", {exact: true}).fill("b".repeat(64));
  await custodian.getByRole("button", {name: "Register evaluation plan", exact: true}).click();
  await expect(custodian.getByText("The evaluation plan is registered and cannot be changed.", {exact: true})).toBeVisible();
  await expect(custodian.getByRole("button", {name: "Register evaluation plan", exact: true})).toHaveCount(0);
  await expect(custodian.getByText("Wait for the Owner to open collection.", {exact: true})).toBeVisible();
  await page.getByRole("button", {name: "Refresh study status", exact: true}).click();
  await page.getByRole("button", {name: "Open collection", exact: true}).click();
  await expect(page.getByText("Collecting. The custodian verifies participants and portraits; you see counts only.", {exact: true})).toBeVisible();

  const person = await open("study-fixture-holdout-person");
  const participant = await person.newPage();
  await participant.goto(`/research/studies?study=${study}`);
  await expect(participant.getByRole("option", {name: "custodian"})).toHaveCount(0);
  await expect(participant.getByRole("checkbox")).toHaveCount(5);
  await participant.getByLabel("I confirm I am an adult (18+).", {exact: true}).check();
  await expect(participant.getByRole("button", {name: "Accept this consent version", exact: true})).toBeDisabled();
  for (const box of await participant.getByRole("checkbox").all()) await box.check();
  await participant.getByRole("button", {name: "Accept this consent version", exact: true}).click();
  await expect(participant.getByRole("button", {name: "Download my consent receipts", exact: true})).toBeVisible();
  await expect(participant.getByRole("heading", {name: "Holdout progress", exact: true})).toHaveCount(0);
  const receipt = (await (await person.request.get(`${base}/${study}`)).json()).memberships[0].id as string;

  await custodian.getByRole("button", {name: "Refresh study status", exact: true}).click();
  await expect(custodian.getByText("Next: verify the participants who are waiting.", {exact: true})).toBeVisible();
  await custodian.getByLabel("Find a receipt code", {exact: true}).fill(receipt.slice(0, 8));
  await expect(custodian.locator(".study-member")).toHaveCount(1);
  await custodian.getByLabel("Opaque verification reference", {exact: true}).fill("fixture-holdout-person");
  await custodian.getByRole("button", {name: "Verify participation", exact: true}).click();
  await expect(custodian.getByRole("button", {name: "Suspend study eligibility", exact: true})).toBeVisible();
  const csrf = (await (await person.request.get("/api/v1/auth/csrf")).json()).csrf_token as string;
  const upload = await person.request.post(`${base}/${study}/photos`, {data: image(), headers: {Origin: origin, "X-CSRF-Token": csrf, "Content-Type": "image/png",
    "X-Upload-Metadata": encodeURIComponent(JSON.stringify({...command(), self_portrait: true, adult_confirmed: true, rights_confirmed: true, fixture_confirmed: true, pose: "frontal", lighting: "diffuse"}))}});
  expect(upload.status()).toBe(201);
  await custodian.getByRole("button", {name: "Refresh study status", exact: true}).click();
  await expect(custodian.locator(".study-photo-card").getByText(receipt)).toBeVisible();
  await custodian.getByRole("button", {name: "Approve portrait", exact: true}).click();
  await expect(custodian.getByText("0 of 30 people have a portrait with at least 3 independent ratings", {exact: true})).toBeVisible();
  // The Owner sees the same counts, but no portraits or participants.
  await page.getByRole("button", {name: "Refresh study status", exact: true}).click();
  await expect(page.getByRole("heading", {name: "Holdout progress", exact: true})).toBeVisible();
  await expect(page.locator(".study-photo-card, .study-member")).toHaveCount(0);
  await expect(page.getByRole("heading", {name: "Secure development export", exact: true})).toHaveCount(0);
  // Four more simulated contributors and three raters, through the same API as the page.
  const send = async (context: typeof keeper, path: string, data: object) => {
    const token = (await (await context.request.get("/api/v1/auth/csrf")).json()).csrf_token as string;
    const response = await context.request.post(`${base}${path}`, {data, headers: {Origin: origin, "X-CSRF-Token": token}});
    expect(response.ok(), `${path}: ${await response.text()}`).toBe(true);
    return response.json();
  };
  const join = async (name: string, role: string) => {
    const context = await open(name);
    const {consent} = await (await context.request.get(`${base}/${study}`)).json();
    const {member_id} = await send(context, "/join", {study_id: study, role, consent_id: consent.id, consent_sha256: consent.sha256, adult_confirmed: true, voluntary: true,
      understood: true, research_permission: true, fixture_confirmed: true, independence_confirmed: true});
    await send(keeper, `/${study}/members/${member_id}/review`, {...command(), approved: true, verification_reference: name});
    return context;
  };
  const extra = [];
  for (let i = 1; i < 5; i++) {
    const context = await join(`study-fixture-holdout-person-${i}`, "contributor"); extra.push(context);
    const token = (await (await context.request.get("/api/v1/auth/csrf")).json()).csrf_token as string;
    const sent = await context.request.post(`${base}/${study}/photos`, {data: image(800 + i), headers: {Origin: origin, "X-CSRF-Token": token, "Content-Type": "image/png",
      "X-Upload-Metadata": encodeURIComponent(JSON.stringify({...command(), self_portrait: true, adult_confirmed: true, rights_confirmed: true, fixture_confirmed: true, pose: "frontal", lighting: "diffuse"}))}});
    expect(sent.status()).toBe(201);
    await send(keeper, `/${study}/photos/${(await sent.json()).id}/review`, {...command(), approved: true, reason: "Generated picture"});
  }
  const raters = await Promise.all([0, 1, 2].map(i => join(`study-fixture-holdout-rater-${i}`, "rater")));
  await Promise.all(raters.map(async (context, i) => {
    for (;;) {
      const next = await send(context, `/${study}/assignments`, command());
      if (!next) break;
      const at = `/${study}/assignments/${next.id}`;
      expect((await context.request.get(`${base}${at}/content`)).status()).toBe(200);
      const {not_before} = await send(context, `${at}/view`, command());
      await new Promise(resolve => setTimeout(resolve, Math.max(0, Date.parse(not_before) - Date.now()) + 100));  // The real minimum viewing time.
      await send(context, `${at}/rating`, {score: i + 2, skip: false});
    }
  }));
  await page.getByRole("button", {name: "Refresh study status", exact: true}).click();
  await expect(page.getByText("5 of 30 people have a portrait with at least 3 independent ratings", {exact: true})).toBeVisible();
  await page.getByRole("button", {name: "Close collection", exact: true}).click();
  await expect(page.getByText("Study action saved.", {exact: true})).toBeVisible();
  await custodian.getByRole("button", {name: "Refresh study status", exact: true}).click();
  await custodian.getByRole("button", {name: "Seal closed holdout", exact: true}).click();
  await expect(custodian.getByText("Next: approve the evaluation below after the operator checks technical readiness.", {exact: true})).toBeVisible();
  await expect(custodian.getByRole("button", {name: "Approve one evaluation", exact: true})).toBeDisabled();
  const endpoint = `/api/v1/research/studies/${study}`;
  const view = async (api: APIRequestContext) => (await api.get(endpoint)).json();
  const sealed = await view(keeper.request);
  // Submit a short-lived approval through the real proxy so expiry uses the API clock.
  const approval = await post(keeper.request, `${endpoint}/holdout-evaluation/approve`, {
    ...command(),
    plan_sha256: "a".repeat(64),
    candidate_manifest_sha256: "b".repeat(64),
    seal_sha256: sealed.seal_sha256,
    consent_sha256: sealed.consent.sha256,
    consent_review_reference: "generated-review",
    independence_review_reference: "generated-review",
    valid_until: new Date(Date.now() + 5000).toISOString(),
    reviewed_evaluation_only: true,
  });
  expect(approval.status()).toBe(200);
  await expect.poll(async () => (await view(keeper.request)).holdout_progress.evaluation.stage,
    {timeout: 15000}).toBe("expired");
  const expired = (await view(keeper.request)).holdout_progress.evaluation;
  await custodian.getByRole("button", {name: "Refresh study status", exact: true}).click();
  await expect(custodian.getByText("The custody approval has expired.", {exact: true})).toBeVisible();
  await expect(custodian.getByRole("button", {name: "Approve one evaluation", exact: true})).toHaveCount(0);
  await expect(custodian.getByRole("button", {name: "Renew evaluation approval", exact: true})).toBeDisabled();
  await custodian.getByLabel("Consent review reference", {exact: true}).fill("generated-renewal-review");
  await custodian.getByLabel("Independence review reference", {exact: true}).fill("generated-renewal-review");
  await custodian.getByLabel("I checked the consent and independence evidence, and the operator is ready to run the evaluation now.", {exact: true}).check();
  await custodian.getByRole("button", {name: "Renew evaluation approval", exact: true}).click();
  await expect(custodian.getByText("The custodian renewed approval for the same evaluation.", {exact: true})).toBeVisible();
  const renewed = (await view(keeper.request)).holdout_progress.evaluation;
  expect(renewed.stage).toBe("approved");
  expect(renewed.previous_approval_id).toBe(expired.approval_id);
  expect(renewed.approval_id).not.toBe(expired.approval_id);
  expect(Date.parse(renewed.valid_until)).toBeGreaterThan(Date.parse(expired.valid_until));
  const evaluation = custodian.getByRole("region", {name: "Sealed evaluation"});
  await expect(evaluation.locator("time")).toHaveAttribute("datetime", renewed.valid_until);
  await expect(evaluation.getByText(expired.approval_id, {exact: true})).toBeVisible();
  await custodian.getByRole("button", {name: "Review study audit", exact: true}).click();
  await expect(custodian.getByRole("row").filter({hasText: "Holdout approval renewed"})).toContainText(renewed.approval_id);
  // The Owner can follow the stage but has no evaluation controls.
  await page.getByRole("button", {name: "Refresh study status", exact: true}).click();
  await expect(page.getByText("The custodian has approved one evaluation.", {exact: true})).toBeVisible();
  await expect(page.getByRole("button", {name: /Approve one evaluation|Renew evaluation approval/})).toHaveCount(0);
  await expect(page.getByText(renewed.approval_id, {exact: true})).toHaveCount(0);
  for (const view of [page, custodian, participant]) expect(await view.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  if (process.env.AUVYLEN_STUDY_VISUAL_DIR) await custodian.screenshot({path: path.join(process.env.AUVYLEN_STUDY_VISUAL_DIR, "holdout-custodian-mobile.png"), fullPage: true, animations: "disabled"});
  await custodian.getByRole("button", {name: "中文", exact: true}).click();
  await expect(custodian.getByRole("heading", {name: "留出研究进度", exact: true})).toBeVisible();
  await expect(custodian.getByRole("heading", {name: "封存评估", exact: true})).toBeVisible();
  // Withdrawal still works after sealing, and both roles see that the seal is unusable.
  participant.on("dialog", dialog => void dialog.accept());
  await participant.getByRole("button", {name: "Withdraw and delete my study data", exact: true}).click();
  await expect(participant.getByText("contributor · Withdrawn", {exact: false})).toBeVisible();
  await page.getByRole("button", {name: "Refresh study status", exact: true}).click();
  await expect(page.getByText("The seal is no longer valid because some of its data is no longer available. Do not evaluate it. It cannot be resealed; start a new study if you need a replacement.", {exact: true})).toBeVisible();
  for (const context of [person, keeper, ...extra, ...raters]) await context.close();
});
