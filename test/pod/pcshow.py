"""The Podcasts line-breaking rules (tools/pod_wrap.py): kinsoku rules, width bounds and ellipsis."""
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import pod_show, pod_wrap

_FONT = []


def font():
    if not _FONT: _FONT.append(pod_show.Font(pod_show.font_path(WORK)))
    return _FONT[0]


def wrap_tests(ctx):
    """The Python line breaker's kinsoku rules: no line starts with closing punctuation, none ends with an opening bracket."""
    expect = ctx.expect
    adv_of = lambda s, px: [font().width(c, px) for c in s]
    cjk = '你好，世界！“引号”（括号）《书名》「直角」、顿号；分号：冒号。省略号…破折号——结束？'
    bad_start, bad_end, over, count = [], [], [], 0
    for room in range(40, 300, 3):
        adv = adv_of(cjk, 16)
        for line in pod_wrap.wrap(cjk, adv, room, 6, adv_of('…', 16)[0]):
            count += 1
            if line[0] in pod_wrap.NO_START: bad_start.append((room, line))
            if line[-1] in pod_wrap.NO_END: bad_end.append((room, line))
            if sum(adv_of(line, 16)) > room + 20: over.append((room, line))
    expect(count > 100 and not bad_start and not bad_end, f'kinsoku over {count} lines: no line starts with closing punctuation ({bad_start[:2]}) or ends with an opening bracket ({bad_end[:2]})')
    expect(not over, f'and no line is wider than its room ({over[:2]})')
    adv = adv_of('abc def ghi', 16)
    expect(pod_wrap.wrap('abc def ghi', adv, 1000, 2, 16) == ['abc def ghi'] and pod_wrap.wrap('abc def ghi', adv, 40, 1, 16)[-1].endswith('…'), 'text that fits has no ellipsis; one line of room cuts with one')


SECTIONS = [wrap_tests]
