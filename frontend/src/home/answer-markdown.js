import { Marked } from 'marked';
import DOMPurify from 'dompurify';

function escapeText(text) {
  return text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
}

const markdown = new Marked({
  gfm: true,
  breaks: true,
  renderer: {
    html: ({text}) => escapeText(text),
    image: ({text}) => escapeText(text)
  }
});

export function renderAnswer(container, source) {
  const fragment = DOMPurify.sanitize(markdown.parse(source), {
    RETURN_DOM_FRAGMENT: true,
    ALLOWED_TAGS: ['p','br','hr','strong','em','del','h1','h2','h3','h4','h5','h6',
      'blockquote','ul','ol','li','pre','code','table','thead','tbody','tr','th','td','a'],
    ALLOWED_ATTR: ['href','align','start'],
    ALLOWED_URI_REGEXP: /^(?:https?:\/\/|mailto:)/i
  });
  for (const link of fragment.querySelectorAll('a[href]')) {
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
  }
  for (const table of fragment.querySelectorAll('table')) {
    const wrapper = document.createElement('div');
    wrapper.className = 'answer-table-scroll';
    table.replaceWith(wrapper);
    wrapper.append(table);
  }
  container.classList.add('answer-markdown');
  container.replaceChildren(fragment);
}
