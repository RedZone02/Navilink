"""2.3.1: makes face_checks.txt - the Messages screen and a banner with the senders' Discord pictures"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pc'))
from navilink import main as n  # noqa: E402


class Out(object):
    def note(self, *a): pass
    event = state = note


def face(r, g, b):
    """a made-up 28 x 28 picture: a ring of colour on white"""
    rows = []
    for y in range(n.AVATAR):
        row = []
        for x in range(n.AVATAR):
            d = (x - 13.5) ** 2 + (y - 13.5) ** 2
            row.append((r, g, b) if d > 49 else (250, 250, 250))
        rows.append(row)
    out = []
    for row in rows:
        line = bytearray()
        for r5, g6, b5 in ((c[0] >> 3, c[1] >> 2, c[2] >> 3) for c in row):
            v = (r5 << 11) | (g6 << 5) | b5
            line += bytes((v & 255, v >> 8))
        out.append(bytes(line))
    return out


def pictures(tiles):
    s = n.PictureSender(Out())
    s.hello({'np': 1})
    out = []
    for t in tiles:
        s.want(t.kind, t)
    for _ in range(200):
        data = s.step(100.0)
        if not data:
            break
        out.extend(data.decode('ascii').splitlines())
        out.append('#tick 20')
        job = s.job
        s.answer(job['id'], job['count'], 2 if job['pos'] >= len(job['tile'].rows) else 1, 100.0)
    return out


if __name__ == '__main__':
    msgs = [{'id': 31, 'when': 0, 'who': 'くも', 'where': 'direct message', 'body': 'こんにちは!',
             'uid': '1', 'avatar': 'x'},
            {'id': 30, 'when': 0, 'who': 'Ștefan', 'where': '#general · Club', 'body': 'gata, începem',
             'uid': '2', 'avatar': 'y'},
            {'id': 29, 'when': 0, 'who': 'Jonas', 'where': 'direct message', 'body': 'no picture: the letter'}]
    painter = n.Painter(Out(), plain=True)
    tiles = list(n.MessageBoard(Out()).tiles(painter, msgs).values())
    tiles.append(n.avatar_tile(8, 'f1', face(237, 66, 69), (237, 66, 69)))
    tiles.append(n.avatar_tile(9, 'f2', face(59, 165, 93), (59, 165, 93)))
    tiles.append(n.avatar_tile(10, 'f3', None, (88, 101, 242)))
    lines = ['# 2.3.1: the senders\' pictures (made by make_face_checks.py)', '#connected 1', '#tick 100', 'O 1 1',
             'E 29 0 3 Jonas|direct message|no picture: the letter', 'E 30 0 2 Stefan|#general - Club|gata, incepem']
    lines += pictures(tiles)
    lines += ['#view 10', '#tick 200', '#shot chk/messages_faces.ppm', '#view 1', '#tick 200',
              'E 31 1 0 ?|direct message|?', '#tick 200', '#banner 1', '#tick 300', '#shot chk/banner_face.ppm',
              '# over the Music screen too (2.3.1): it goes after six seconds, and a tap on the next one opens Messages',
              '#tick 6500', '#banner 0', '#shot chk/banner_gone.ppm',
              'E 32 1 0 Jonas|direct message|again', '#tick 200', '#banner 1', '#down 240 40', '#up 240 40', '#screen 10']
    open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'face_checks.txt'), 'w').write('\n'.join(lines) + '\n')
