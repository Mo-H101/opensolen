import DOMPurify from 'dompurify';

const EXTERNAL_LINK_ATTRS = ['href', 'xlink:href'];

let hooksRegistered = false;

function ensureSvgHooks(): void {
  if (hooksRegistered) return;
  hooksRegistered = true;

  DOMPurify.addHook('uponSanitizeAttribute', (node, data) => {
    const attrName = (data.attrName || '').toLowerCase();
    // Strip all inline event handlers defensively
    if (attrName.startsWith('on')) {
      data.keepAttr = false;
      return;
    }
    // Block external href / xlink:href (allow only local #fragment references inside SVG)
    if (EXTERNAL_LINK_ATTRS.includes(attrName)) {
      const val = (data.attrValue || '').trim();
      if (!val.startsWith('#')) {
        data.keepAttr = false;
        if (node && typeof node.removeAttribute === 'function') {
          node.removeAttribute(data.attrName);
        }
      }
    }
  });
}

/**
 * Scrub rendered Mermaid SVG through DOMPurify, stripping `<script>`,
 * `<foreignObject>`, inline `on*` handlers, and external `href` / `xlink:href`
 * attributes to prevent EchoLeak / XSS inside rendered diagrams.
 */
export function sanitizeMermaidSvg(rawSvg: string): string {
  if (!rawSvg) return '';
  ensureSvgHooks();
  return DOMPurify.sanitize(rawSvg, {
    USE_PROFILES: { svg: true, svgFilters: true },
    FORBID_TAGS: ['script', 'foreignObject', 'iframe', 'object', 'embed', 'audio', 'video'],
    FORBID_ATTR: [
      'onload',
      'onerror',
      'onclick',
      'onmouseover',
      'onfocus',
      'onanimationstart',
    ],
  });
}
