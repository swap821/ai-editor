import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { asksTheWeb, sourcesOf, withoutSources } from './webAnswer';
import { WebSources } from './WebSources';

const ANSWER = [
  'Version 5 is the newest. See https://elsewhere.example/x',
  '',
  'Sources:',
  '1. www.maker.example: Releases: all of them',
  'https://www.maker.example/releases',
  '2. blog.example: Your bank, sign in here',
  'https://blog.example/news?id=2',
].join('\n');

describe('an answer from the internet', () => {
  it.each([
    'search the web for the newest Ollama',
    'Please, look up the weather in Pune online',
    'google the newest NVIDIA driver',
    'can you look this up on the internet?',
    'find out on the web who made it',
    'Ollama ke bare me internet pe dekho',
  ])('is asked for by name: %s', (said) => expect(asksTheWeb(said)).toBe(true));

  it.each([
    'How does the internet work?',
    'What is the newest Ollama version?',
    'Is the internet access part done?',
    'look at this web page design',
    'Do you use google models?',
    'search my files for the plan',
    '',
  ])('is not, and stays on the laptop: %s', (said) => expect(asksTheWeb(said)).toBe(false));

  it('keeps the list of pages apart from what is said', () => {
    expect(withoutSources(ANSWER)).toBe('Version 5 is the newest. See https://elsewhere.example/x');
    expect(withoutSources('No list here. Sources: none')).toBe('No list here. Sources: none');
    expect(sourcesOf(ANSWER)).toEqual([
      { href: 'https://www.maker.example/releases', site: 'maker.example', title: 'Releases: all of them' },
      { href: 'https://blog.example/news?id=2', site: 'blog.example', title: 'Your bank, sign in here' },
    ]);
  });

  it('makes a link of nothing but a web address', () => {
    const list = (line) => sourcesOf(`x\n\nSources:\n1. a: b\n${line}`);
    for (const line of ['javascript:alert(1)', 'file:///C:/x', 'data:text/html,x', 'see https://a.example', '/chat', '']) {
      expect(list(line)).toEqual([]);
    }
  });

  it('shows the name of the site before the title a page gives itself', () => {
    render(<WebSources text={ANSWER} />);
    const links = screen.getAllByRole('link');
    expect(links).toHaveLength(2);
    expect(links[1]).toHaveTextContent('blog.example Your bank, sign in here');
    expect(links[1]).toHaveAttribute('href', 'https://blog.example/news?id=2');
    for (const link of links) expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('shows nothing where there is no list', () => {
    const { container } = render(<WebSources text="Just a sentence." />);
    expect(container).toBeEmptyDOMElement();
  });
});
