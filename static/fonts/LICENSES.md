# Bundled font licenses

These font files are served locally so the application does not request Google Fonts or any CDN at runtime.

| Family | File | Upstream | License |
| --- | --- | --- | --- |
| League Gothic | `league-gothic-400.woff2` | https://fonts.google.com/specimen/League+Gothic | SIL Open Font License 1.1 |
| Voltaire | `voltaire-400.woff2` | https://fonts.google.com/specimen/Voltaire | SIL Open Font License 1.1 |
| Source Code Pro | `source-code-pro-400.woff2`, `source-code-pro-500.woff2`, `source-code-pro-600.woff2` | https://fonts.google.com/specimen/Source+Code+Pro | SIL Open Font License 1.1 |

Retrieved 2026-12-05 from the Google Fonts CSS endpoint using the `latin` subset only. The files are unmodified WOFF2 payloads. The SIL Open Font License permits bundling and redistribution; copyright remains with the respective authors. See https://openfontlicense.org/ for the full license text.

Chinese text intentionally falls back to installed system CJK fonts (PingFang SC, Hiragino Sans GB, Microsoft YaHei, Noto Sans CJK) rather than bundling a large CJK font.
