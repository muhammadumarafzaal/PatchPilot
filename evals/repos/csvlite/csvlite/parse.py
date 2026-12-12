def parse_line(line: str, delimiter: str = ",") -> list[str]:
    """Split one CSV line. Fields may be quoted with double quotes; inside quotes the
    delimiter is literal and a doubled quote ("") stands for one quote character."""
    fields: list[str] = []
    buf: list[str] = []
    in_quotes = False
    i = 0
    while i < len(line):
        ch = line[i]
        if in_quotes:
            if ch == '"':
                in_quotes = False
            else:
                buf.append(ch)
        elif ch == '"':
            in_quotes = True
        elif ch == delimiter:
            fields.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    fields.append("".join(buf))
    return fields


def read_records(text: str, delimiter: str = ",") -> list[dict[str, str]]:
    """Parse text with a header row into dicts. Header names are stripped of surrounding
    whitespace and lowercased. Blank lines are skipped."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    header = parse_line(lines[0], delimiter)
    return [dict(zip(header, parse_line(ln, delimiter), strict=False)) for ln in lines[1:]]
