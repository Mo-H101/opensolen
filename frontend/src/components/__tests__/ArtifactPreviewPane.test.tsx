import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MarkdownMessage } from '../MarkdownMessage';
import { ArtifactPreviewPane } from '../ArtifactPreviewPane';

describe('Live Artifact Preview detection & sandboxing', () => {
  it('shows Preview button on html, svg, and mermaid code blocks, but not on python', () => {
    const onPreview = vi.fn();
    const md = [
      '```html\n<h1>Hello</h1>\n```',
      '```svg\n<svg width="10" height="10"><circle cx="5" cy="5" r="4"/></svg>\n```',
      '```mermaid\ngraph TD;\nA-->B;\n```',
      '```python\nprint("hello")\n```',
    ].join('\n\n');

    render(<MarkdownMessage content={md} isDark={true} onPreviewArtifact={onPreview} />);

    const previewButtons = screen.getAllByRole('button', { name: /preview/i });
    expect(previewButtons).toHaveLength(3);

    fireEvent.click(previewButtons[0]);
    expect(onPreview).toHaveBeenCalledWith(
      expect.objectContaining({
        language: 'html',
        code: '<h1>Hello</h1>',
      })
    );
  });

  it('enforces strict iframe sandbox without allow-same-origin for HTML & SVG', () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <ArtifactPreviewPane
        artifact={{ language: 'html', code: '<div>Hi</div>', title: 'Test HTML' }}
        isDark={true}
        onClose={onClose}
      />
    );

    const htmlIframe = screen.getByTitle('HTML Artifact Preview') as HTMLIFrameElement;
    expect(htmlIframe).toBeInTheDocument();
    const sandboxAttr = htmlIframe.getAttribute('sandbox') || '';
    expect(sandboxAttr).toContain('allow-scripts');
    expect(sandboxAttr).not.toContain('allow-same-origin');
    expect(sandboxAttr).not.toContain('allow-top-navigation');

    rerender(
      <ArtifactPreviewPane
        artifact={{
          language: 'svg',
          code: '<svg><rect width="10" height="10" /></svg>',
          title: 'Test SVG',
        }}
        isDark={false}
        onClose={onClose}
      />
    );

    const svgIframe = screen.getByTitle('SVG Artifact Preview') as HTMLIFrameElement;
    const svgSandbox = svgIframe.getAttribute('sandbox') || '';
    expect(svgSandbox).toContain('allow-scripts');
    expect(svgSandbox).not.toContain('allow-same-origin');
  });

  it('supports switching between Preview and Code tabs and closing via button or Escape', () => {
    const onClose = vi.fn();
    render(
      <ArtifactPreviewPane
        artifact={{ language: 'html', code: '<p>Canvas</p>', title: 'Demo' }}
        isDark={true}
        onClose={onClose}
      />
    );

    expect(screen.getByTitle('HTML Artifact Preview')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^code$/i }));
    expect(screen.queryByTitle('HTML Artifact Preview')).not.toBeInTheDocument();
    expect(screen.getByText('<p>Canvas</p>')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^preview$/i }));
    expect(screen.getByTitle('HTML Artifact Preview')).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /close preview/i }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
