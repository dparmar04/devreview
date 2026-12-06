# Fixed Metric Definitions

Fixed metric definitions (do not change without the human):

- *Finding:* `{file, line, severity, message}` produced by the reviewer for one case.
- *Match:* a finding matches a buggy location if the file is the same and `start_line - 3 <= line <= end_line + 3` (tolerance is configurable, default 3).
- *Buggy case caught* = at least one finding matches. **Recall** = caught buggy cases / buggy cases.
- *Clean case flagged* = at least one finding on a clean case. **False-alarm rate** = flagged clean cases / clean cases.
- **Finding precision** = matched findings / all findings.
- **Cost per bug caught** = total spend / caught buggy cases.
- Always print the raw counts next to every percentage.
