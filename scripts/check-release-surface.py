"""Record outbound destinations and browser-executable surfaces for release review."""
import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path


SNAPSHOT = Path('.github/release-surface.json')


def digest(value):
    return hashlib.sha256(value).hexdigest()


def json_urls(value, path=()):
    if isinstance(value, dict):
        if 'id' in value:
            path += (['id', value['id']],)
        for key, child in sorted(value.items()):
            yield from json_urls(child, path + (key,))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from json_urls(child, path + (index,))
    elif isinstance(value, str) and (path and path[-1] in ('url', 'href', 'src') or
                                    value.strip().lower().startswith(('http:', 'https:', '//', 'javascript:', 'data:'))):
        yield json.dumps([path, value], ensure_ascii=True)


class Surface(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = set()
        self.positions = {}
        self.script = None

    def record(self, kind, value):
        index = self.positions.get(kind, 0)
        self.positions[kind] = index + 1
        self.items.add(f'{kind}[{index}] {value}')

    def destination(self, kind, value):
        self.record(kind, json.dumps(value, ensure_ascii=True))

    def handle_starttag(self, tag, attrs):
        params = dict(attrs)
        for name, value in attrs:
            if not value:
                continue
            if name in ('href', 'xlink:href', 'action', 'formaction', 'src', 'data', 'srcset', 'ping', 'poster'):
                self.destination(f'{tag}:{name}', value)
            if name.startswith('on') or name == 'srcdoc':
                self.record(f'{tag}:{name}', 'sha256:' + digest(value.encode()))
        if tag == 'base' and params.get('href'):
            self.items.add('base ' + params['href'])
        if tag == 'meta' and (params.get('http-equiv') or '').lower() == 'refresh':
            self.record('meta:refresh', (params.get('content') or ''))
        if tag == 'script':
            if params.get('src'):
                keys = ('src', 'integrity', 'crossorigin', 'type')
                self.record('script:load', json.dumps({k: params[k] for k in keys if k in params}, sort_keys=True))
            self.script = ((params.get('type') or '').strip().lower(), [])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if self.script is not None:
            self.script[1].append(data)

    def handle_endtag(self, tag):
        if tag != 'script' or self.script is None:
            return
        script_type, parts = self.script
        self.script = None
        source = ''.join(parts).strip()
        if not source:
            return
        if script_type in ('application/json', 'application/ld+json'):
            for url in json_urls(json.loads(source)):
                self.record('embedded-json:url', url)
        else:
            self.record('script:inline', 'sha256:' + digest(source.encode()))


def inventory(root):
    entries = {}
    for path in sorted(root.rglob('*')):
        rel = path.relative_to(root)
        if any(part.startswith('.') for part in rel.parts):
            continue
        if path.is_symlink():
            raise ValueError(f'Unsupported symbolic link: {rel.as_posix()}')
        if not path.is_file() or rel == SNAPSHOT:
            continue
        suffix = path.suffix.lower()
        if suffix in ('.html', '.htm', '.svg'):
            parser = Surface()
            parser.feed(path.read_text(encoding='utf-8-sig'))
            parser.close()
            parser.handle_endtag('script')
            items = parser.items
        elif suffix in ('.js', '.mjs', '.cjs', '.wasm'):
            items = {'executable sha256:' + digest(path.read_bytes().replace(b'\r\n', b'\n') if suffix != '.wasm' else path.read_bytes())}
        elif path.name == 'resources-data.json':
            parser = Surface()
            for url in json_urls(json.loads(path.read_text(encoding='utf-8-sig'))):
                parser.record('resource-data:url', url)
            items = parser.items
        else:
            continue
        if items:
            entries[rel.as_posix()] = sorted(items)
    return entries


def diff(old, new):
    for path in sorted(set(old) | set(new)):
        before, after = set(old.get(path, [])), set(new.get(path, []))
        for item in sorted(before - after):
            yield '-', path, item
        for item in sorted(after - before):
            yield '+', path, item


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('candidate', type=Path)
    ap.add_argument('--baseline', type=Path, help='trusted base checkout, for a review diff')
    ap.add_argument('--record', action='store_true', help='refresh the review manifest locally')
    args = ap.parse_args()
    manifest = args.candidate / SNAPSHOT
    current = inventory(args.candidate)
    if args.record:
        manifest.parent.mkdir(exist_ok=True)
        manifest.write_text(json.dumps(current, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
        return 0
    if args.baseline:
        for change in diff(inventory(args.baseline), current):
            print(json.dumps(change, ensure_ascii=True))
    if manifest.parent.is_symlink() or manifest.is_symlink() or not manifest.is_file() or json.loads(manifest.read_text(encoding='utf-8')) != current:
        print('Release surface changed without a matching review manifest.')
        return 1
    print('Release surface matches review manifest. Review any listed changes before merging.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
