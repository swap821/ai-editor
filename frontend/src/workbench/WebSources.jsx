import { sourcesOf } from './webAnswer';
import './WebSources.css';

/** The pages an answer from the internet rests on, as links. */
export function WebSources({ text }) {
  const sources = sourcesOf(text);
  if (sources.length === 0) return null;
  return (
    <span className="gagos-sources">
      <span className="gagos-sources__name">Sources</span>
      <ol>
        {sources.map(({ href, site, title }) => (
          <li key={href}>
            <a href={href} target="_blank" rel="noopener noreferrer">
              <strong>{site}</strong> {title}
            </a>
          </li>
        ))}
      </ol>
    </span>
  );
}
