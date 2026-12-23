import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MarkdownMessage } from '../MarkdownMessage';

describe('MarkdownMessage local screenshot image guard', () => {
  it('omits bare relative local screenshot <img> tags completely when inline attached images are present', () => {
    const md =
      'Here is the Amazon page:\n\n![Amazon screenshot](page-2026-12-21T10-11-39-911Z.png)\n\nDone.';

    const { container } = render(
      <MarkdownMessage content={md} isDark={true} hasAttachedImages={true} />
    );

    expect(container.querySelectorAll('img')).toHaveLength(0);
    expect(screen.getByText(/Here is the Amazon page:/)).toBeInTheDocument();
    expect(screen.getByText(/Done\./)).toBeInTheDocument();
  });

  it('renders a non-broken inline chip without an <img> tag for bare local filenames when no attached images exist', () => {
    const md = 'Captured ![Amazon homepage](amazon_screenshot.png) successfully.';

    const { container } = render(
      <MarkdownMessage content={md} isDark={false} hasAttachedImages={false} />
    );

    expect(container.querySelectorAll('img')).toHaveLength(0);
    expect(screen.getByText('Amazon homepage')).toBeInTheDocument();
  });

  it('still renders valid /api/files/ and raster data:image/ images normally while blocking external https:// into click-to-open chips', () => {
    const md = [
      '![Vault image](/api/files/42/content)',
      '![Remote image](https://example.com/photo.png)',
      '![Inline data](data:image/png;base64,iVBORw0KGgo=)',
    ].join('\n\n');

    const { container } = render(
      <MarkdownMessage content={md} isDark={true} hasAttachedImages={true} />
    );

    const imgs = Array.from(container.querySelectorAll('img'));
    expect(imgs).toHaveLength(2);
    expect(imgs[0]).toHaveAttribute('src', '/api/files/42/content');
    expect(imgs[1]).toHaveAttribute('src', 'data:image/png;base64,iVBORw0KGgo=');

    const externalChip = screen.getByTestId('external-image-chip');
    expect(externalChip).toHaveAttribute('href', 'https://example.com/photo.png');
    expect(externalChip.textContent).toContain('example.com');
  });

  it('blocks unsafe javascript: image src without emitting an <img> tag', () => {
    const md = '![XSS](javascript:alert(1))';
    const { container } = render(
      <MarkdownMessage content={md} isDark={true} hasAttachedImages={true} />
    );
    expect(container.querySelectorAll('img')).toHaveLength(0);
  });
});
