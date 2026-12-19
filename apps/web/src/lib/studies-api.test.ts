import {describe,expect,it} from "vitest";
import {allowedApiPath,requestBodyLimit} from "./api-proxy-policy";
import {requestError} from "./account-api";
import {studyErrors,studyAssignmentSchema,studyStatusSchema} from "./studies-api";
import {translate} from "./i18n/catalog";
const id="12345678-1234-4234-9234-123456789abc";
describe("private study contracts and proxy boundary",()=>{
  it("allows only explicit workflow endpoints, including isolated native preview",()=>{
    for(const suffix of ["","/status","/join","/resolve-invite",`/${id}`,`/${id}/consent`,`/${id}/action`,`/${id}/withdraw`,`/${id}/receipts`,`/${id}/audit`,`/${id}/quality`,`/${id}/members/${id}/review`,`/${id}/photos`,`/${id}/photos/${id}/content`,`/${id}/photos/${id}/delete`,`/${id}/photos/${id}/review`,`/${id}/assignments`,`/${id}/assignments/${id}/content`,`/${id}/assignments/${id}/view`,`/${id}/assignments/${id}/rating`,`/${id}/exports`,`/${id}/exports/${id}`,`/${id}/exports/${id}/content`]) expect(allowedApiPath(`v1/research/studies${suffix}`),suffix).toBe(true);
    for(const suffix of ["/public","/../owner/users",`/${id}/holdout/export`,`/${id}/weights`,`/${id}/photos/${id}`,`/${id}/members/${id}/login`,`/${id}/exports/${id}/extra`]) expect(allowedApiPath(`v1/research/studies${suffix}`),suffix).toBe(false);
    for(const suffix of ["status","jobs",`jobs/${id}`,`jobs/${id}/delete`]) expect(allowedApiPath(`v1/research/native-preview/${suffix}`)).toBe(true);
    expect(allowedApiPath("v1/research/native-preview/weights")).toBe(false);
    const aiImport = `v1/research/studies/${id}/ai-annotations`;
    expect(allowedApiPath(aiImport)).toBe(true);
    expect(allowedApiPath(`${aiImport}/photos`)).toBe(true);
    expect(allowedApiPath(`${aiImport}/photos/${id}`)).toBe(false);
    expect(requestBodyLimit(aiImport)).toBe(1024*1024);
    const human = `v1/research/studies/${id}/external-human-ratings`;
    expect(allowedApiPath(human)).toBe(true);
    expect(allowedApiPath(`${human}/extra`)).toBe(false);
    expect(allowedApiPath("v1/research/studies/invalid/external-human-ratings")).toBe(false);
    expect(requestBodyLimit(human)).toBe(1024 * 1024);
    const external = `v1/research/studies/${id}/external-imports`;
    expect(allowedApiPath(external)).toBe(true);
    expect(allowedApiPath(`${external}/extra`)).toBe(false);
    expect(requestBodyLimit(external)).toBe(200 * 1024 * 1024);
    expect(allowedApiPath(`${external}/preflight`)).toBe(true);
    expect(allowedApiPath(`${external}/preflight/extra`)).toBe(false);
    expect(requestBodyLimit(`${external}/preflight`)).toBe(1024 * 1024);
  });
  it("localizes safe failures without rendering arbitrary server text",()=>{
    for(const [code,message] of Object.entries(studyErrors)){
      expect(requestError("/research/studies",409,JSON.stringify({detail:code})).message).toBe(message);
      expect(translate("zh-CN",message)).not.toBe(message);
    }
    for(const detail of ["private@example.test","__proto__","constructor",{secret:"never render"}]) expect(requestError("/research/studies",503,JSON.stringify({detail})).message).toBe("Service temporarily unavailable.");
  });
  it("retains disabled consumer scoring and hides blind-repeat metadata",()=>{
    expect(studyStatusSchema.safeParse({enabled:true,real_collection_enabled:false,owner:false,consumer_scoring_enabled:true,export_min_raters:5}).success).toBe(false);
    expect(studyStatusSchema.safeParse({enabled:true,real_collection_enabled:false,owner:false,consumer_scoring_enabled:false,export_min_raters:2}).success).toBe(false);
    expect(studyAssignmentSchema.parse({id,expires_at:"time",not_before:"time",repeat:true})).not.toHaveProperty("repeat");
    expect(translate("zh-CN","left")).toBe("更喜欢左侧");
    expect(translate("zh-CN","right")).toBe("更喜欢右侧");
    for(const key of ["Front-facing","Left-facing","Right-facing","Other pose","Diffuse lighting","Side lighting","Low light","Other lighting","DRAFT","OPEN","PAUSED","CLOSED","SEALED","contributor","rater","custodian","I confirm I am an adult (18+).","I read and understood this version and am participating voluntarily.","I authorize the processing, human ratings, model training and uses described in this exact consent version, including any commercial use it states. I do not authorize public display.","I confirm this is an authorized test-fixture workflow, not real participant collection."]) expect(translate("zh-CN",key)).not.toBe(key);
  });
});


it("keeps large bodies limited to the exact study photograph endpoint",()=>{
  expect(requestBodyLimit(`v1/research/studies/${id}/photos`)).toBe(6*1024*1024);
  for(const path of [`v1/research/studies/${id}/exports`,`v1/research/studies/${id}/consent`,`v1/research/studies/${id}/photos/${id}/review`,`v1/research/studies/${id}/assignments`]) expect(requestBodyLimit(path)).toBe(1024*1024);
});
