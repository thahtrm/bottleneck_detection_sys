import assert from 'node:assert/strict';
import test from 'node:test';
import { parseChatBlocks, parseInlineMarkdown, pinChatToLatest, splitChatText } from './pmChatText.js';

test('issue keys and slack labels become issue tokens', () => {
  const parts = splitChatText('[Tăng rủi ro] <https://example/browse/DEMO-41|DEMO-41> đang chặn DEMO-18');
  assert.deepEqual(
    parts.filter((part) => part.type === 'issue').map((part) => part.key),
    ['DEMO-41', 'DEMO-18'],
  );
});

test('plain text stays text', () => {
  assert.deepEqual(splitChatText('Chưa có trong hệ thống.'), [{ type: 'text', text: 'Chưa có trong hệ thống.' }]);
});

test('pinChatToLatest moves the viewport to the newest row', () => {
  const viewport = { scrollTop: 0, scrollHeight: 900 };
  pinChatToLatest(viewport);
  assert.equal(viewport.scrollTop, 900);
});

test('pinChatToLatest ignores a missing viewport', () => {
  pinChatToLatest(null);
});

test('parseInlineMarkdown parses bold, italic, code, issue keys, and report chips', () => {
  const tokens = parseInlineMarkdown('Mã DEMO-20 là **Xây dựng JWT** và `auth` *gấp* [[report:7]]');
  assert.equal(tokens.find((t) => t.type === 'issue')?.key, 'DEMO-20');
  assert.equal(tokens.find((t) => t.type === 'strong')?.children[0].text, 'Xây dựng JWT');
  assert.equal(tokens.find((t) => t.type === 'code')?.text, 'auth');
  assert.equal(tokens.find((t) => t.type === 'em')?.children[0].text, 'gấp');
  assert.equal(tokens.find((t) => t.type === 'report')?.id, 7);
});

test('parseChatBlocks splits paragraphs, headings, and lists', () => {
  const blocks = parseChatBlocks('## Tóm tắt\n\nĐoạn 1\n\n- Mục A\n- Mục B\n\n1. Bước 1\n2. Bước 2');
  assert.deepEqual(
    blocks.map((b) => b.type),
    ['heading', 'p', 'ul', 'ol'],
  );
  assert.deepEqual(blocks[2].items, ['Mục A', 'Mục B']);
  assert.deepEqual(blocks[3].items, ['Bước 1', 'Bước 2']);
});
