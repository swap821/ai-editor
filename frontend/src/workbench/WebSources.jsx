import { Fragment } from 'react';
import { address, sourcesOf } from './webAnswer';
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

/** What a sentence of GAGOS rests on: its lines, a web address among them as a link. */
export function Proofs({ lines }) {
  return (
    <p>
      {lines.flatMap((line) => line.split('\n')).map((line, i) => {
        const url = address(line);
        return (
          <Fragment key={i}>
            {i > 0 ? '\n' : null}
            {url ? <a href={url.href} target="_blank" rel="noopener noreferrer">{line}</a> : line}
          </Fragment>
        );
      })}
    </p>
  );
}
