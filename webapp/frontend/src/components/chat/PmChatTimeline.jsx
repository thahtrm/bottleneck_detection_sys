import React, { useEffect, useRef } from 'react';
import { Button, Group, ScrollArea, Stack, Text } from '@mantine/core';
import { parseChatBlocks, parseInlineMarkdown, pinChatToLatest } from '../pmChatText';

const FAILED_LINE = 'Chưa tạo được đề xuất bám dữ liệu.';
const PENDING_LINE = 'Đang trả lời…';
const KIND_LABEL = {
  user: 'PM',
  assistant: 'Hệ thống',
  report: 'Báo cáo',
  urgent: 'Việc gấp',
};

function renderLeafTokens(tokens, prefix, onOpenIssue, onOpenReport) {
  return tokens.map((part, idx) => {
    const key = `${prefix}-${idx}`;
    if (part.type === 'issue') {
      return (
        <Button
          key={`${part.key}-${key}`}
          variant="subtle"
          size="compact-xs"
          className="pm-chat-link-btn"
          onClick={() => onOpenIssue?.(part.key)}
        >
          {part.key}
        </Button>
      );
    }
    if (part.type === 'report') {
      return (
        <button
          key={`r-${part.id}-${key}`}
          type="button"
          className="pm-chat-report-chip"
          onClick={() => onOpenReport?.(part.id)}
        >
          Xem báo cáo #{part.id}
        </button>
      );
    }
    if (part.type === 'code') {
      return (
        <code
          key={key}
          style={{
            fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
            fontSize: '0.9em',
            padding: '1px 5px',
            borderRadius: 4,
            background: 'rgba(15, 23, 42, 0.06)',
          }}
        >
          {part.text}
        </code>
      );
    }
    if (part.type === 'strong') {
      return (
        <strong key={key}>
          {renderLeafTokens(part.children, `${key}-b`, onOpenIssue, onOpenReport)}
        </strong>
      );
    }
    if (part.type === 'em') {
      return (
        <em key={key}>
          {renderLeafTokens(part.children, `${key}-i`, onOpenIssue, onOpenReport)}
        </em>
      );
    }
    return <React.Fragment key={key}>{part.text}</React.Fragment>;
  });
}

function MessageBody({ body, onOpenIssue, onOpenReport }) {
  const blocks = parseChatBlocks(body);
  return (
    <div className="pm-chat-body">
      {blocks.map((block, bIdx) => {
        const key = `blk-${bIdx}`;
        const mb = bIdx < blocks.length - 1 ? 8 : 0;
        if (block.type === 'heading') {
          return (
            <div key={key} style={{ fontWeight: 700, marginBottom: mb, fontSize: block.level === 1 ? '1.05em' : '1em' }}>
              {renderLeafTokens(parseInlineMarkdown(block.text), key, onOpenIssue, onOpenReport)}
            </div>
          );
        }
        if (block.type === 'ul') {
          return (
            <ul key={key} style={{ margin: `0 0 ${mb}px 0`, paddingLeft: 20 }}>
              {block.items.map((item, iIdx) => (
                <li key={`${key}-${iIdx}`} style={{ marginBottom: iIdx < block.items.length - 1 ? 4 : 0 }}>
                  {renderLeafTokens(parseInlineMarkdown(item), `${key}-${iIdx}`, onOpenIssue, onOpenReport)}
                </li>
              ))}
            </ul>
          );
        }
        if (block.type === 'ol') {
          return (
            <ol key={key} style={{ margin: `0 0 ${mb}px 0`, paddingLeft: 20 }}>
              {block.items.map((item, iIdx) => (
                <li key={`${key}-${iIdx}`} style={{ marginBottom: iIdx < block.items.length - 1 ? 4 : 0 }}>
                  {renderLeafTokens(parseInlineMarkdown(item), `${key}-${iIdx}`, onOpenIssue, onOpenReport)}
                </li>
              ))}
            </ol>
          );
        }
        return (
          <div key={key} style={{ marginBottom: mb }}>
            {block.lines.map((line, lIdx) => (
              <React.Fragment key={`${key}-${lIdx}`}>
                {renderLeafTokens(parseInlineMarkdown(line), `${key}-${lIdx}`, onOpenIssue, onOpenReport)}
                {lIdx < block.lines.length - 1 ? <br /> : null}
              </React.Fragment>
            ))}
          </div>
        );
      })}
    </div>
  );
}

function CitationChips({ citations }) {
  if (!Array.isArray(citations) || citations.length === 0) return null;
  return (
    <Group gap={6} mt={4}>
      {citations.map((citation, index) => {
        const label = citation?.label || citation?.id || citation?.type || `Nguồn ${index + 1}`;
        return (
          <span key={`${label}-${index}`} className="pm-chat-citation" title={label}>
            {label}
          </span>
        );
      })}
    </Group>
  );
}

export default function PmChatTimeline({
  messages = [],
  isError = false,
  error = null,
  onOpenIssue,
  onOpenReport,
  style,
}) {
  const viewport = useRef(null);

  useEffect(() => {
    pinChatToLatest(viewport.current);
  }, [messages]);

  return (
    <ScrollArea style={{ flex: 1, minHeight: 0, ...style }} viewportRef={viewport} offsetScrollbars>
      <Stack gap="sm">
        {messages.map((message) => (
          <Stack key={message.id} gap={4} align={message.kind === 'user' ? 'flex-end' : 'flex-start'}>
            {message.kind === 'urgent' ? (
              <span className="pm-chat-badge">Việc gấp</span>
            ) : (
              <Text className="pm-chat-meta">{KIND_LABEL[message.kind] || message.kind}</Text>
            )}
            <div className={`pm-chat-bubble${message.kind === 'user' ? ' pm-chat-bubble-user' : ''}`}>
              {message.body ? (
                <MessageBody body={message.body} onOpenIssue={onOpenIssue} onOpenReport={onOpenReport} />
              ) : message.recommendation_status === 'pending' ? null : (
                <Text className="pm-chat-meta"> </Text>
              )}
              {message.report_id && message.kind === 'user' ? (
                <Group gap={6} mt={6}>
                  <button
                    type="button"
                    className="pm-chat-report-chip"
                    onClick={() => onOpenReport?.(message.report_id)}
                  >
                    Đã đính kèm #{message.report_id}
                  </button>
                </Group>
              ) : null}
              <CitationChips citations={message.citations} />
            </div>
            {message.recommendation_status === 'pending' && (
              <Text className="pm-chat-meta">{PENDING_LINE}</Text>
            )}
            {message.recommendation_status === 'failed' && !(message.body || '').includes(FAILED_LINE) && (
              <Text className="pm-chat-error">{FAILED_LINE}</Text>
            )}
          </Stack>
        ))}
        {isError && (
          <Text className="pm-chat-error">{error?.message || 'Không tải được tin nhắn.'}</Text>
        )}
      </Stack>
    </ScrollArea>
  );
}
