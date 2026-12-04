const ISSUE_KEY = /^[A-Z][A-Z0-9]+-\d+$/;
const TOKEN = /<[^|>]*\|([^>]+)>|([A-Z][A-Z0-9]+-\d+)/g;
const INLINE_TOKEN = /\[\[report:(\d+)\]\]|`([^`\n]+)`|\*\*([^*\n]+?)\*\*|__([^_\n]+?)__|\*([^*\n]+?)\*/g;

export function splitChatText(body) {
  const text = body || '';
  const parts = [];
  let last = 0;
  for (const match of text.matchAll(TOKEN)) {
    const start = match.index ?? 0;
    if (start > last) parts.push({ type: 'text', text: text.slice(last, start) });
    const label = match[1];
    const bare = match[2];
    if (label && ISSUE_KEY.test(label)) parts.push({ type: 'issue', key: label });
    else if (label) parts.push({ type: 'text', text: label });
    else if (bare) parts.push({ type: 'issue', key: bare });
    last = start + match[0].length;
  }
  if (last < text.length) parts.push({ type: 'text', text: text.slice(last) });
  if (parts.length === 0) parts.push({ type: 'text', text: '' });
  return parts;
}

export function parseInlineMarkdown(line) {
  const text = String(line || '');
  const tokens = [];
  let last = 0;
  for (const match of text.matchAll(INLINE_TOKEN)) {
    const start = match.index ?? 0;
    if (start > last) {
      tokens.push(...splitChatText(text.slice(last, start)));
    }
    if (match[1] !== undefined) {
      tokens.push({ type: 'report', id: Number(match[1]) });
    } else if (match[2] !== undefined) {
      tokens.push({ type: 'code', text: match[2] });
    } else if (match[3] !== undefined || match[4] !== undefined) {
      const inner = match[3] ?? match[4];
      tokens.push({ type: 'strong', children: splitChatText(inner) });
    } else if (match[5] !== undefined) {
      tokens.push({ type: 'em', children: splitChatText(match[5]) });
    }
    last = start + match[0].length;
  }
  if (last < text.length) {
    tokens.push(...splitChatText(text.slice(last)));
  }
  return tokens.length ? tokens : [{ type: 'text', text: '' }];
}

export function parseChatBlocks(body) {
  const lines = String(body || '').replace(/\r\n/g, '\n').split('\n');
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const raw = lines[i];
    const trimmed = raw.trim();
    if (!trimmed) {
      i += 1;
      continue;
    }

    const headingMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
    if (headingMatch) {
      blocks.push({ type: 'heading', level: headingMatch[1].length, text: headingMatch[2] });
      i += 1;
      continue;
    }

    if (/^[-*•]\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*•]\s+/, ''));
        i += 1;
      }
      blocks.push({ type: 'ul', items });
      continue;
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ''));
        i += 1;
      }
      blocks.push({ type: 'ol', items });
      continue;
    }

    const paraLines = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,3})\s+/.test(lines[i].trim()) &&
      !/^[-*•]\s+/.test(lines[i].trim()) &&
      !/^\d+\.\s+/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i]);
      i += 1;
    }
    blocks.push({ type: 'p', lines: paraLines });
  }

  return blocks;
}

export function pinChatToLatest(viewport) {
  if (!viewport) return;
  viewport.scrollTop = viewport.scrollHeight;
}
