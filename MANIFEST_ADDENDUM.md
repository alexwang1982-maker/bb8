# AUDIT_MANIFEST 补遗（生成元数据文件）

> 本补遗只说明 `AUDIT_MANIFEST.md` §3 未自包含的 4 个生成元数据文件；不构成审计结论。

| 文件 | SHA256 | 说明 |
|---|---|---|
| AUDIT_MANIFEST.md | bb61b9134e1b7106b8117a18c11bbaf102b83b507a408020db29a5eaca578c75 | 主清单（1881 个资料文件的逐项表） |
| AUDIT_FILE_SHA256.tsv | 8bc8b736bc8a3f63a9edc89463ed0f59b24438fe1c8748fb750bf5e98d5294c2 | 1881 个资料文件机器可读哈希（不含本补遗/元数据自引用） |
| FIRMWARE_SHA256.tsv | ba39d297074eb930e9d293d2af80e316ecefbe89e4d5d2c2d1acc729d986a250 | 固件子集 1766 个文件逐项哈希 |
| REDACTION_LOG.md | 202aba3d02ee3eb9aaa9726d5992f9f71431705302edfedf91ac898017af5a65 | 16 个脱敏文件的原始/包内哈希对照 |

git 提交共跟踪 1885 个文件 = 1881 个资料文件 + 上述 4 个元数据文件。后续 `MANIFEST_ADDENDUM.md` 自身不列入哈希，避免自引用。
