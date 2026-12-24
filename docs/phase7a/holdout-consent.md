# Independent holdout consent (sample, testing only)

Prepared 2026-12-23. **Not approved and not in use.** The Owner's "Publish a new consent
version" form starts from this text when the study is an independent holdout
(`apps/web/src/lib/study-consent-holdout.ts`; a test keeps this page identical to it). It is a
drafting aid, not legal advice. The legal review and publishing rules in
[consent.md](consent.md) apply here too, and existing consent versions and receipts are
not changed.

It differs from the development sample in four ways:

- Portraits and ratings are used **to test** the model, never to train it or tune it.
- People who took part in, or were pictured in, an earlier Auvylen study cannot join.
- An independent custodian, not the Owner, checks age and reviews portraits.
- It explains that withdrawal cancels a frozen test set.

The text says the test copy is deleted within `[N]` days. The evaluator reads the stored portraits
in place and writes no copy; see
[holdout-campaign.md](holdout-campaign.md#what-is-still-missing).

## English

```text
Auvylen independent portrait test: participant information and consent (version [N], [DATE])

Who runs this study: [OPERATOR LEGAL NAME], [COUNTRY]. Removal and questions: [REMOVAL CONTACT]. Study data is stored on a private server operated by [HOSTING PROVIDER] in [COUNTRY/REGION].

What the study is for: We collect portraits of consenting adults and independent 1-5 ratings from other consenting adults. We use them only to test how well Auvylen's aesthetic rating model agrees with people. They are not used to train the model or to choose its settings. Auvylen is a commercial, paid service: the test results help decide whether the model may be offered to paying customers, and may be reported to them. By agreeing, you allow this commercial use. Your photos are never shown to customers or the public, never sold, never used for marketing, advertising or identity recognition, and never sent to third-party AI providers.

Who can take part: Only adults aged 18 or over who have not taken part in an earlier Auvylen portrait or rating study, and whose photos were not used in one. Before you can upload or rate, an independent custodian checks your age privately using [AGE CHECK METHOD, e.g. a government ID shown on a video call]. The custodian does not keep a copy of the document; they record only an opaque reference showing the check was done. Your age is never guessed from your face. One account per person. Your account cannot later join a study used for training.

If you contribute portraits: Upload 1 to 3 recent photos that show only you, that you took yourself or have the photographer's permission to share, and that you are happy for adult raters to see. Each photo must show one adult only. The custodian reviews every photo before raters see it. The people developing the model cannot see your photos through the study website. Stored copies have their metadata (such as location) removed.

If you rate: You will see other participants' portraits one at a time, in random order, and give each a 1-5 rating: 1 = much less attractive than average, 3 = about average, 5 = much more attractive than average. You never rate your own photos, and you will not see the model's or other raters' scores. Do not copy, screenshot, share or try to identify anyone you see. You may skip any photo.

What the ratings mean: Ratings are personal, subjective impressions of a photo. They do not measure anyone's worth, health or objective beauty. Being rated by strangers may feel uncomfortable. Contributors do not receive their individual ratings.

How the test works: When collection ends, the custodian freezes the photos and ratings so that they cannot be changed. The finished model is then run on the frozen photos and compared with the ratings. The model does not learn from them. Only aggregate, non-identifying results are reported.

Withdrawal and deletion: Taking part is voluntary. You can stop at any time without giving a reason and without any effect on your Auvylen account or Credits. Use "Withdraw and delete my study data" on the study page, or contact [REMOVAL CONTACT]. Withdrawal immediately removes access to your portraits and ratings and deletes them from the study. If the test data was already frozen, withdrawal also cancels that freeze, and your data will not be used in any later test. Aggregate results that were already reported cannot be recalled. Any copy made for the test is deleted under the operator's copy register, and deleted data may remain in encrypted backups for up to [BACKUP RETENTION, e.g. 14 days] until they expire.

Retention: Portraits are deleted automatically [RETENTION DAYS, at most 90] days after upload, or earlier when you withdraw. Ratings are deleted with the portrait they belong to, or when you withdraw. Test copies are deleted within [N] days of the test. To prove consent and handle removal requests, we keep a minimal record: this consent version, your acceptance time, a pseudonymous participant code and audit entries, for [RECORD RETENTION] after the study ends.

Your rights: You can ask what data we hold about you, ask for a copy, ask for correction or deletion, and complain to [DATA PROTECTION AUTHORITY]. Compensation: [NONE / DESCRIBE].

Changes: If this text changes, collection pauses and you must accept the new version before any new upload or rating.
```

## 简体中文

```text
Auvylen 独立肖像测试：参与者须知与同意书（第 [N] 版，[日期]）

研究负责人：[运营者法定名称]，[国家]。删除请求与咨询：[删除联系方式]。研究数据存放于 [托管服务商] 在 [国家/地区] 运营的私有服务器。

研究目的：我们收集自愿参与的成年人的肖像照片，以及其他自愿参与的成年人给出的独立 1-5 分评分，仅用于测试 Auvylen 的审美评分模型与真人评分的一致程度。这些数据不会用于训练模型，也不会用于选择模型设置。Auvylen 是商业付费服务：测试结果将用于判断该模型能否提供给付费用户，并可能向用户公布。您同意即表示允许上述商业用途。您的照片绝不会向用户或公众展示，不会出售，不会用于营销、广告或身份识别，也不会发送给第三方人工智能服务商。

参与条件：仅限年满 18 周岁，且未参加过 Auvylen 以往的肖像或评分研究、照片也未被用于此类研究的成年人。在您上传或评分之前，独立保管人会通过 [年龄核验方式，例如视频通话中出示的政府签发证件] 私下核验您的年龄。保管人不会保留证件副本，只记录一个表明已完成核验的不透明编号。我们绝不会根据面部外貌推测年龄。每人仅限一个账户。您的账户以后不能参加用于训练的研究。

如果您提供肖像：请上传 1 至 3 张近期照片，照片中只能有您本人，须为您自己拍摄或已获得摄影者许可分享，并且您愿意让成年评分者看到。每张照片只能包含一名成年人。所有照片在评分者看到之前都会经过保管人审核。模型开发人员无法通过研究网站查看您的照片。存储的副本会删除元数据（例如位置信息）。

如果您参与评分：您将按随机顺序逐张查看其他参与者的肖像，并给出 1-5 分：1 = 明显低于平均吸引力，3 = 大约平均，5 = 明显高于平均吸引力。您不会评价自己的照片，也看不到模型或其他评分者的评分。请勿复制、截图、分享或试图识别您看到的任何人。您可以跳过任何照片。

评分的含义：评分是对照片的个人主观印象，不衡量任何人的价值、健康或客观美丑。被陌生人评分可能让人感到不适。提供肖像者不会收到自己的单项评分。

测试方式：采集结束后，保管人会冻结照片和评分，使其无法更改。随后用已完成的模型对冻结的照片进行评分，并与真人评分比较。模型不会从中学习。我们只报告汇总的、无法识别个人的结果。

退出与删除：参与完全自愿。您可以随时退出，无需说明理由，也不会影响您的 Auvylen 账户或积分。请在研究页面使用“撤回并删除我的研究数据”，或联系 [删除联系方式]。撤回后，系统会立即停止访问您的肖像和评分，并将其从研究中删除。如果测试数据已经冻结，撤回也会使该冻结失效，您的数据不会再用于之后的任何测试。已经报告的汇总结果无法收回。为测试制作的副本将按运营者的副本登记册删除；已删除的数据可能在加密备份中保留最多 [备份保留期，例如 14 天]，直至备份过期。

保存期限：肖像在上传后 [保存天数，最多 90] 天自动删除，或在您撤回时提前删除。评分会随所属肖像一起删除，或在您撤回时删除。测试副本在测试后 [N] 天内删除。为证明同意并处理删除请求，我们会在研究结束后保留最少的记录 [记录保存期限]：本同意书版本、您的同意时间、一个化名参与者编号以及审计记录。

您的权利：您可以查询我们持有的关于您的数据、索取副本、要求更正或删除，并可向 [数据保护监管机构] 投诉。报酬：[无 / 说明]。

变更：如本文本发生变更，采集将暂停，您须接受新版本后才能继续上传或评分。
```
