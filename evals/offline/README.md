# G5.3 conflict corpus

`g53_conflicts.json` is the deterministic conflict acceptance corpus. Each row records server/base versions, expected result, whether the original may change, and expected conflict-copy count. `offline/tests/test_sync.py::test_offline_conflict_corpus` consumes every row and checks the live sync endpoint. Browser queue and private snapshot behavior is covered in `theme/tests/test_offline_browser.py`.
