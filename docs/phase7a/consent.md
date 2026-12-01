# Phase 7A participant consent (sample, commercial scoring)

Prepared 2026-12-01. **Not approved and not in use.** This is the sample that the Owner's
"Publish a new consent version" form starts from (`apps/web/src/lib/study-consent.ts`; a
test keeps this page identical to it). It is a drafting aid, not legal advice. Replace
every `[BRACKETED]` item with the reviewed value; the API refuses to publish a **real**
study's consent while any bracketed item remains (`study_consent_placeholders`).

Before publishing it for a real study, a qualified reviewer for every jurisdiction where
participants live must approve the final text (see [rollout.md](rollout.md#before-real-collection)).
Portraits are personal data everywhere; in mainland China, facial images are
sensitive personal information under PIPL and need separate consent and a cross-border
transfer basis if the server is abroad. In the UK/EU, check the lawful basis, the
processor contract with the host and the retention schedule.

What this version changes from the Phase 7A research sample:

- It **grants commercial use**: training and testing the model behind Auvylen's paid 1-10
  photo score. The old sample was non-commercial; studies that used it can never feed a
  commercial model.
- Adults only, with **documented age**: staff check an age document outside the app and
  record only an opaque reference. Age is never inferred from a face.
- The rating scale is **1-5** (1 much less attractive than average, 3 about average,
  5 much more attractive than average), matching `DatasetEvidence.rating_scale`.
- It states withdrawal, deletion, backup expiry, retention and what a trained model keeps.

The app presents this text with separate, unticked confirmations (adult, read and
voluntary, permission for the uses in this exact version), and a further confirmation
on every upload (own portrait, adult, rights). The consent SHA-256 binds the exact text,
contact, rights reference, study, partition, retention and version; a new version pauses
collection and needs fresh acceptance.

Fill the **Removal contact and operator** fields (English and Chinese) with a monitored
address that is not a personal phone number. Put the reviewer's opaque reference in
**Rights review reference**; never names, emails or ID numbers.

## English

```text
Auvylen portrait rating study: participant information and consent (version [N], [DATE])

Who runs this study: [OPERATOR LEGAL NAME], [COUNTRY]. Removal and questions: [REMOVAL CONTACT]. Study data is stored on a private server operated by [HOSTING PROVIDER] in [COUNTRY/REGION].

What the study is for: We collect portraits of consenting adults and independent 1-5 ratings from other consenting adults. We use them to train and test Auvylen's aesthetic rating model. Auvylen is a commercial, paid service: the trained model will be used to give paying customers a 1-10 score for photos of themselves. By agreeing, you allow this commercial use. Your photos are never shown to customers or the public, never sold, never used for marketing, advertising or identity recognition, and never sent to third-party AI providers.

Who can take part: Only adults aged 18 or over. Before you can upload or rate, study staff check your age privately using [AGE CHECK METHOD, e.g. a government ID shown on a video call]. Staff do not keep a copy of the document; they record only an opaque reference showing the check was done. Your age is never guessed from your face. One account per person.

If you contribute portraits: Upload 2 to 3 recent photos that show only you, that you took yourself or have the photographer's permission to share, and that you are happy for adult raters to see. Each photo must show one adult only. Staff review every photo before raters see it. Stored copies have their metadata (such as location) removed.

If you rate: You will see other participants' portraits one at a time, in random order, and give each a 1-5 rating: 1 = much less attractive than average, 3 = about average, 5 = much more attractive than average. You never rate your own photos, and you will not see the model's or other raters' scores. Do not copy, screenshot, share or try to identify anyone you see. You may skip any photo.

What the ratings mean: Ratings are personal, subjective impressions of a photo. They do not measure anyone's worth, health or objective beauty. Being rated by strangers may feel uncomfortable. Contributors do not receive their individual ratings.

What the model keeps: The model learns statistical patterns from many photos and ratings. It does not store your photo, but it is shaped by it. Aggregate, non-identifying results may be reported.

Withdrawal and deletion: Taking part is voluntary. You can stop at any time without giving a reason and without any effect on your Auvylen account or Credits. Use "Withdraw and delete my study data" on the study page, or contact [REMOVAL CONTACT]. Withdrawal immediately removes access to your portraits and ratings, deletes them from the study, and revokes every export that contains them. Your data will not be used in any new training run. Any released model trained with your data will be taken out of use within [N] days, and replaced only by a model trained without your data. Files that were already copied for training are deleted under the operator's copy register, and deleted data may remain in encrypted backups for up to [BACKUP RETENTION, e.g. 14 days] until they expire. Machine "unlearning" without retraining is not promised.

Retention: Portraits are deleted automatically [RETENTION DAYS, at most 90] days after upload, or earlier when you withdraw. Ratings are deleted with the portrait they belong to, or when you withdraw. Training copies are deleted within [N] days of each training run. To prove consent and handle removal requests, we keep a minimal record: this consent version, your acceptance time, a pseudonymous participant code and audit entries, for [RECORD RETENTION] after the study ends. Released model weights are kept for as long as Auvylen uses them, subject to the withdrawal rule above.

Your rights: You can ask what data we hold about you, ask for a copy, ask for correction or deletion, and complain to [DATA PROTECTION AUTHORITY]. Compensation: [NONE / DESCRIBE].

Changes: If this text changes, collection pauses and you must accept the new version before any new upload or rating.
```

## 简体中文

```text
Auvylen 肖像评分研究：参与者须知与同意书（第 [N] 版，[日期]）

研究负责人：[运营者法定名称]，[国家]。删除请求与咨询：[删除联系方式]。研究数据存放于 [托管服务商] 在 [国家/地区] 运营的私有服务器。

研究目的：我们收集自愿参与的成年人的肖像照片，以及其他自愿参与的成年人给出的独立 1-5 分评分，用于训练和测试 Auvylen 的审美评分模型。Auvylen 是商业付费服务：训练出的模型将用于为付费用户的本人照片给出 1-10 分的评分。您同意即表示允许上述商业用途。您的照片绝不会向用户或公众展示，不会出售，不会用于营销、广告或身份识别，也不会发送给第三方人工智能服务商。

参与条件：仅限年满 18 周岁的成年人。在您上传或评分之前，研究人员会通过 [年龄核验方式，例如视频通话中出示的政府签发证件] 私下核验您的年龄。工作人员不会保留证件副本，只记录一个表明已完成核验的不透明编号。我们绝不会根据面部外貌推测年龄。每人仅限一个账户。

如果您提供肖像：请上传 2 至 3 张近期照片，照片中只能有您本人，须为您自己拍摄或已获得摄影者许可分享，并且您愿意让成年评分者看到。每张照片只能包含一名成年人。所有照片在评分者看到之前都会经过工作人员审核。存储的副本会删除元数据（例如位置信息）。

如果您参与评分：您将按随机顺序逐张查看其他参与者的肖像，并给出 1-5 分：1 = 明显低于平均吸引力，3 = 大约平均，5 = 明显高于平均吸引力。您不会评价自己的照片，也看不到模型或其他评分者的评分。请勿复制、截图、分享或试图识别您看到的任何人。您可以跳过任何照片。

评分的含义：评分是对照片的个人主观印象，不衡量任何人的价值、健康或客观美丑。被陌生人评分可能让人感到不适。提供肖像者不会收到自己的单项评分。

模型保留的内容：模型从大量照片和评分中学习统计规律。模型不会存储您的照片，但会受到它的影响。我们可能报告汇总的、无法识别个人的结果。

退出与删除：参与完全自愿。您可以随时退出，无需说明理由，也不会影响您的 Auvylen 账户或积分。请在研究页面使用“撤回并删除我的研究数据”，或联系 [删除联系方式]。撤回后，系统会立即停止访问您的肖像和评分，将其从研究中删除，并撤销所有包含这些数据的导出。您的数据不会再用于任何新的训练。任何使用过您数据训练并已发布的模型，将在 [N] 天内停止使用；如有替换模型，只会使用不含您数据训练的模型。已复制用于训练的文件将按运营者的副本登记册删除；已删除的数据可能在加密备份中保留最多 [备份保留期，例如 14 天]，直至备份过期。我们不承诺在不重新训练的情况下实现“机器遗忘”。

保存期限：肖像在上传后 [保存天数，最多 90] 天自动删除，或在您撤回时提前删除。评分会随所属肖像一起删除，或在您撤回时删除。训练副本在每次训练后 [N] 天内删除。为证明同意并处理删除请求，我们会在研究结束后保留最少的记录 [记录保存期限]：本同意书版本、您的同意时间、一个化名参与者编号以及审计记录。已发布的模型权重在 Auvylen 使用期间保留，但须遵守上述撤回规则。

您的权利：您可以查询我们持有的关于您的数据、索取副本、要求更正或删除，并可向 [数据保护监管机构] 投诉。报酬：[无 / 说明]。

变更：如本文本发生变更，采集将暂停，您须接受新版本后才能继续上传或评分。
```
