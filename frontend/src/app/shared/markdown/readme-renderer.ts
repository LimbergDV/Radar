import DOMPurify from 'dompurify';
import { Marked } from 'marked';

/** Lo mínimo del repo que hace falta para resolver rutas relativas. */
export interface ReadmeRepo {
  full_name: string;
  default_branch: string;
  html_url: string;
}

const RAW_HOST = 'https://raw.githubusercontent.com';

const marked = new Marked({ gfm: true, breaks: false });

/** Convierte markdown de README en HTML saneado y con las rutas resueltas. */
export function renderReadme(markdown: string, repo: ReadmeRepo): string {
  const html = marked.parse(markdown ?? '', { async: false }) as string;

  const doc = new DOMParser().parseFromString(html, 'text/html');
  rewriteUrls(doc, repo);

  return DOMPurify.sanitize(doc.body.innerHTML, {
    ADD_ATTR: ['target', 'rel', 'align', 'width', 'height'],
    FORBID_TAGS: ['style', 'form', 'input', 'iframe'],
  });
}

function rewriteUrls(doc: Document, repo: ReadmeRepo): void {
  const blobBase = `${repo.html_url.replace(/\/$/, '')}/blob/${repo.default_branch || 'main'}`;
  const rawBase = `${RAW_HOST}/${repo.full_name}/${repo.default_branch || 'main'}`;

  for (const img of Array.from(doc.querySelectorAll('img[src]'))) {
    const src = img.getAttribute('src');
    if (src) {
      img.setAttribute('src', resolveUrl(src, rawBase));
    }
  }

  for (const anchor of Array.from(doc.querySelectorAll('a[href]'))) {
    const href = anchor.getAttribute('href');
    if (!href) {
      continue;
    }
    anchor.setAttribute('href', resolveUrl(href, blobBase));

    if (!href.startsWith('#')) {
      anchor.setAttribute('target', '_blank');
      anchor.setAttribute('rel', 'noopener noreferrer');
    }
  }
}

export function resolveUrl(raw: string, base: string): string {
  const url = raw.trim();
  if (!url) {
    return url;
  }
  if (url.startsWith('#') || /^(https?:)?\/\//i.test(url) || /^(mailto|tel|data):/i.test(url)) {
    return url;
  }
  return `${base}/${url.replace(/^\.?\//, '')}`;
}
