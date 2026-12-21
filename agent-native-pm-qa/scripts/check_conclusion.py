"""Offline preflight for a single plain-text Feishu conclusion. No content logging."""
import re
import sys


# One paragraph per point. Check visible markup, not the truth of a claim.
POINT = re.compile(r'([1-9][0-9]*)\. +(.+)')
NON_TEXT = re.compile(
    r'```|~~~|\t|[|｜│┌┐└┘]|!\[|\]\(|https?://|data:image/'
    r'|<\s*/?\s*(?:img|table|svg|canvas|picture|iframe|a)\b'
    r'|(?:参见|见|如|详见)(?:下|上|附)?(?:图|表)(?:所示|[一二三四五六七八九十0-9]|[\s，。；：、]|$)'
    r'|(?:下图|上图|下表|上表|附图|附表)(?:所示|显示|可见|中|为准|[\s，。；：、]|$)',
    re.IGNORECASE,
)


def check(text):
    if not text.strip():
        raise ValueError('正文为空')
    expected = 1
    for line_no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        if NON_TEXT.search(line):
            raise ValueError(f'第 {line_no} 行含图表、链接或格式标记，请改成独立可读的文字')
        match = POINT.fullmatch(line.strip())
        if not match or match[1] != str(expected):
            raise ValueError(f'第 {line_no} 行应为“{expected}. 正文”，每个要点独占一行')
        expected += 1
    return expected - 1


if __name__ == '__main__':
    try:
        count = check(sys.stdin.read())
    except ValueError as exc:
        sys.exit(str(exc))
    print(f'{count} 个要点，格式初检通过。仍需逐点核实内容和覆盖范围。')
