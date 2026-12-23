import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MarkdownMessage } from '../MarkdownMessage';

describe('MarkdownMessage', () => {
  it('allows https links and blocks javascript: and data: XSS links', () => {
    const md = [
      '[Safe Link](https://example.com)',
      '[Evil JS](javascript:alert(1))',
      '[Evil Data](data:text/html,<script>alert(1)</script>)',
    ].join(' | ');

    const { container } = render(<MarkdownMessage content={md} isDark={true} />);

    const safeAnchor = screen.getByRole('link', { name: 'Safe Link' });
    expect(safeAnchor).toHaveAttribute('href', 'https://example.com');
    expect(safeAnchor).toHaveAttribute('target', '_blank');

    // Unsafe links must not have javascript: or data: hrefs
    const allAnchors = Array.from(container.querySelectorAll('a'));
    for (const a of allAnchors) {
      const href = a.getAttribute('href') || '';
      expect(href.toLowerCase()).not.toMatch(/^(javascript|data):/);
    }
  });

  it('renders fenced code blocks and KaTeX math cleanly', () => {
    const md = 'Inline math $E = mc^2$ and code:\n\n```python\nprint("hello")\n```';
    const { container } = render(<MarkdownMessage content={md} isDark={false} />);

    expect(screen.getByText('python')).toBeInTheDocument();
    expect(screen.getByText('print("hello")')).toBeInTheDocument();
    expect(container.querySelector('.katex')).not.toBeNull();
  });

  it('sets dir="auto" for bidirectional RTL/LTR prose and keeps code blocks dir="ltr"', () => {
    const { container } = render(
      <MarkdownMessage content={'سلام دنیا\n\n```js\nconst x = 1;\n```'} isDark={true} />
    );
    expect(container.firstElementChild).toHaveAttribute('dir', 'auto');
    expect(container.querySelector('[dir="ltr"]')).not.toBeNull();
  });
});
