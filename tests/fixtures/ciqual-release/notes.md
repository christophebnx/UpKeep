# ciqual-release

Synthetic CIQUAL XML release (not ANSES data) in the official layout: UTF-8 with BOM, CRLF, values padded
with spaces, decimal comma, `<min missing=" " />` attributes, unmapped constituents (327, 25003) and an
`alim_grp_*` file the importer ignores. Nine foods:

- 1000 plain values; 1001 six-decimal rounding half up (`0,0005` g -> 1 mg, `0,000499` g -> 0 mg);
- 1002 energy `59,5` -> 60; 1003 `-`, `traces`, `TRACES`, `< 0,5`, empty: unknown, never zero;
- 1004 a mapped constituent with no row (sugars): unknown; 1005 every nutrient unknown;
- 1006 a 191-character name; 1007 sugars above carbohydrate (stored as published);
- 1008 code `01008` stored as `1008`; energy and fat at their limits.

`expected.json` gives the stored name and nutrients (kcal, mg) by canonical code.
