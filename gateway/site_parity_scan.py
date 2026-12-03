"""Read-only, source-backed Site capability inventory for KERNEL+ Nexus.

This inventory describes UI/code evidence only. It never establishes running
parity, credentials, worker authority, deployment status or retirement approval.
ZERO_SPEND; Python standard library; no network, imports of inspected code,
or external effects except the explicitly requested manifest output.
"""
from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys

SCHEMA = 'kernel-nexus-site-source-audit/v1'
MAX_INPUT = 2 * 1024 * 1024
MAX_RECORDS = 300
LABEL_LIMIT = 120
INTERACTIVE = {'button', 'a', 'input', 'select', 'textarea', 'form', 'summary'}
BLOCKED = re.compile(r'(?i)(?:password|private.key|api[_ -]?key|bearer\s+|token\s*[:=]|sk-[A-Za-z0-9])')
JS_PATTERNS = {
    'local-storage': re.compile(r'\blocalStorage\b'),
    'indexed-db': re.compile(r'\bindexedDB\b'),
    'network-request': re.compile(r'\b(?:fetch\s*\(|XMLHttpRequest\b)'),
    'clipboard': re.compile(r'\bnavigator\.clipboard\b|\bexecCommand\s*\(\s*[\'\"]copy'),
    'download-export': re.compile(r'\b(?:download\s*=|createObjectURL\s*\(|\.download\s*=)'),
    'file-upload': re.compile(r'\bFileReader\b|\bshowOpenFilePicker\b'),
    'service-worker': re.compile(r'\bserviceWorker\b'),
    'websocket': re.compile(r'\bWebSocket\b'),
    'event-listener': re.compile(r'\baddEventListener\s*\('),
    'device-bridge': re.compile(r'\b(?:AndroidBridge|webkit\.messageHandlers)\b'),
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_label(text: object) -> str:
    value = re.sub(r'\s+', ' ', str(text or '')).strip()
    if BLOCKED.search(value):
        return '[REDACTED: sensitive pattern]'
    return value[:LABEL_LIMIT]


class InventoryParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[dict] = []
        self.stack: list[tuple[str, int | None]] = []
        self.title = ''
        self.heading_count = 0
        self.script_count = 0
        self.external_script_count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        index = None
        if tag in INTERACTIVE and len(self.elements) < MAX_RECORDS:
            line, column = self.getpos()
            index = len(self.elements)
            record = {'id': f'ui-{index + 1:03}', 'kind': 'ui', 'tag': tag,
                      'line': line, 'column': column,
                      'label': safe_label(attr.get('aria-label') or attr.get('title') or attr.get('value') or attr.get('name') or attr.get('id') or ''),
                      'inputType': safe_label(attr.get('type', '')) if tag == 'input' else '',
                      'dataAction': safe_label(attr.get('data-action', ''))}
            if tag == 'a':
                url = attr.get('href') or ''
                record['linkType'] = 'internal' if url.startswith(('#', '/')) else 'external-or-unspecified'
            self.elements.append(record)
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            self.heading_count += 1
        if tag == 'script':
            self.script_count += 1
            if attr.get('src'):
                self.external_script_count += 1
        self.stack.append((tag, index))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if self.stack:
            self.stack.pop()

    def handle_data(self, data: str) -> None:
        if not data.strip():
            return
        for tag, index in reversed(self.stack):
            if tag in ('script', 'style'):
                return
            if tag == 'title':
                self.title = safe_label(self.title + data)
                return
            if index is not None:
                record = self.elements[index]
                if not record['label']:
                    record['label'] = safe_label(data)
                return

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return


def scan_source(source: bytes, *, source_id: str, filename: str) -> dict:
    if not source or len(source) > MAX_INPUT:
        raise ValueError('Source must be between 1 byte and 2 MiB')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._:-]{2,119}', source_id):
        raise ValueError('Unsafe source ID')
    if '/' in filename or '\\' in filename or not filename.lower().endswith(('.html', '.htm')):
        raise ValueError('Only local HTML basename is allowed')
    text = source.decode('utf-8-sig', errors='replace')
    parser = InventoryParser()
    parser.feed(text)
    parser.close()
    code_signals = []
    for name, pattern in JS_PATTERNS.items():
        matches = list(pattern.finditer(text))
        if matches:
            pos = matches[0].start()
            code_signals.append({'id': 'code-' + name, 'kind': 'code-signal', 'signal': name,
                                 'count': len(matches), 'line': text.count('\n', 0, pos) + 1,
                                 'evidenceLevel': 'static-text-only'})
    tag_counts = {}
    for rec in parser.elements:
        tag_counts[rec['tag']] = tag_counts.get(rec['tag'], 0) + 1
    manifest = {
        'schema': SCHEMA, 'mode': 'static-read-only', 'policy': 'ZERO_SPEND',
        'sourceId': source_id, 'fileName': filename, 'sourceSha256': sha256(source),
        'sourceBytes': len(source), 'title': parser.title,
        'counts': {'interactiveElements': len(parser.elements), 'headings': parser.heading_count,
                   'scriptTags': parser.script_count, 'externalScriptTags': parser.external_script_count,
                   'byTag': dict(sorted(tag_counts.items())), 'codeSignals': len(code_signals)},
        'uiEvidence': parser.elements, 'codeSignals': code_signals,
        'assurance': {'sourceReviewed': True, 'sourceAuthenticated': False,
                      'runtimeTested': False, 'newSiteParityVerified': False,
                      'dataMigrationVerified': False, 'ownerApprovedRetirement': False,
                      'authority': 'NONE', 'interpretation': 'Candidate capabilities only; labels may be dynamic or incomplete.'},
        'nextGates': ['authenticate original source and revision', 'map each feature to Nexus route and data model',
                      'run dual-browser interaction parity', 'reconcile local/imported data',
                      'complete independent on-device QA and rollback', 'obtain owner sign-off before retirement']
    }
    return manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description='Scan an authorised local HTML source without executing it')
    p.add_argument('html', type=Path)
    p.add_argument('--source-id', required=True)
    p.add_argument('--output', type=Path)
    args = p.parse_args(argv)
    source = args.html.read_bytes()
    manifest = scan_source(source, source_id=args.source_id, filename=args.html.name)
    serial = json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=True) + '\n'
    if args.output:
        if args.output.resolve() == args.html.resolve():
            raise ValueError('Refusing to overwrite inspected source')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serial, encoding='utf-8')
    else:
        sys.stdout.write(serial)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())