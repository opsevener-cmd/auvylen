const id = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const account = /^v1\/(auth\/(csrf|register|login|logout|me)|account|redeem|credit-products|credit-packs|credit-checkout|credit-purchases\/cp_[0-9a-f]{32}|credit-analyses(?:\/[0-9a-f-]+(?:\/result)?)?)$/;
const research = new RegExp(`^v1/research/(status|aesthetic/(?:status|analyses(?:/${id}(?:/delete)?)?)|jobs(?:/${id}(?:/cancel)?)?|preferences/(models(?:/${id}/(?:edit|delete))?|extractors|train|predict|projects|datasets(?:/${id}(?:/(edit|delete|pairs|readiness|images(?:/${id}/(content|edit|rating|delete))?))?)?))$`);
const study = new RegExp(`^v1/research/studies(?:/(?:status|join|resolve-invite|${id}(?:/(?:consent|action|withdraw|receipts|quality|audit|members/${id}/review|photos(?:/${id}/(?:content|review|delete))?|assignments(?:/${id}/(?:content|view|rating))?|exports(?:/${id}(?:/content)?)?|holdout-evaluation/(?:plan|approve|renew)|external-human-ratings|ai-annotations(?:/photos)?|external-imports(?:/preflight)?))?))?$`);
const nativePreview = new RegExp(`^v1/research/native-preview/(?:status|jobs(?:/${id}(?:/delete)?)?)$`);
const owner = /^v1\/owner\/(overview|users(?:\/usr_[0-9a-f]{32}\/(status|research|credits))?|batches(?:\/batch_[0-9a-f]{32}\/disable)?|jobs|audit)$/;
const photoCheck = /^v1\/photo-check\/(status|consent|analyses|models(?:\/auvylen-v1\/(?:consent|analyses))?)$/;
export function allowedApiPath(path: string): boolean {
  return photoCheck.test(path) || account.test(path) || research.test(path) || owner.test(path) || nativePreview.test(path) || study.test(path);
}

const externalImport = new RegExp(`^v1/research/studies/${id}/external-imports$`);
export const isExternalImport = (path: string) => externalImport.test(path);
const imageSubmission = new RegExp(`^v1/research/(?:preferences/datasets/${id}/images|native-preview/jobs|aesthetic/analyses|studies/${id}/photos)$`);
/** Only exact image submission routes accept the 4 MiB payload plus framing. */
export function requestBodyLimit(path: string): number {
  if (isExternalImport(path)) return 200 * 1024 * 1024;
  return imageSubmission.test(path) || path === "v1/photo-check/analyses" || path === "v1/photo-check/models/auvylen-v1/analyses" ? 6 * 1024 * 1024 : 1024 * 1024;
}
