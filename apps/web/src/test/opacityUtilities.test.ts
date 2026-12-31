import { readdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import postcss from 'postcss';
import tailwindcss from '@tailwindcss/postcss';
import { describe, expect, it } from 'vitest';

const root = process.cwd();
const sourceRoot = resolve(root, 'src');

function sourceFiles(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) return sourceFiles(path);
    return /\.(ts|tsx)$/.test(entry.name) && !path.includes('/test/') ? [path] : [];
  });
}

describe('opacity-modified colour utilities', () => {
  it('emits a CSS rule for every utility used by the app', async () => {
    const classes = new Set<string>();
    const utility = /(?:[a-z-]+:)*(?:bg|border|text|from|to)-[a-z0-9-]+\/(?:\[[0-9.]+\]|[0-9]+)/g;
    for (const path of sourceFiles(sourceRoot)) {
      for (const match of readFileSync(path, 'utf8').matchAll(utility)) classes.add(match[0]);
    }

    // Tailwind 4 (Batch 202) is no longer a PostCSS plugin itself and reads the v3 config
    // through `@config`, resolved from `from` exactly as index.css resolves it.
    const result = await postcss([tailwindcss()])
      .process("@import 'tailwindcss/theme';\n@import 'tailwindcss/utilities';\n@config '../tailwind.config.ts';", {
        from: resolve(root, 'src/index.css'),
      });
    const missing = [...classes].filter((name) => {
      const selector = `.${name.replace(/[^a-zA-Z0-9_-]/g, (character) => `\\${character}`)}`;
      return !result.css.includes(selector);
    });

    expect(classes.size).toBeGreaterThan(50);
    expect(missing, 'opacity utilities with no generated CSS').toEqual([]);
  });

  // Batch 298 (DES-11's guard, review UX scorecard). Since Tailwind 4 (Batch 202) the test
  // above passes even with the fix reverted, because Tailwind 4 makes an opacity rule for any
  // colour. These two fail on a revert, and catch the fault that can still happen: a tint
  // drawn from something other than its own colour's channel token, or a channel token that
  // no longer matches its colour.
  it('draws every opacity utility from its colour token’s RGB channels', async () => {
    const css = readFileSync(resolve(sourceRoot, 'index.css'), 'utf8');
    const tokens = new Set([...css.matchAll(/--([a-z-]+)-rgb:/g)].map((match) => match[1]));
    const classes = new Set<string>();
    const utility = /(?:[a-z-]+:)*(?:bg|border|text|from|to)-[a-z0-9-]+\/(?:\[[0-9.]+\]|[0-9]+)/g;
    for (const path of sourceFiles(sourceRoot)) {
      for (const match of readFileSync(path, 'utf8').matchAll(utility)) classes.add(match[0]);
    }
    const result = await postcss([tailwindcss()]).process(
      "@import 'tailwindcss/theme';\n@import 'tailwindcss/utilities';\n@config '../tailwind.config.ts';",
      { from: resolve(root, 'src/index.css') },
    );
    const rules: [string, string][] = [];
    result.root.walkRules((rule) => {
      rules.push([rule.selector, rule.toString()]);
    });
    let projectColours = 0;
    const offToken = [...classes].filter((name) => {
      const selector = `.${name.replace(/[^a-zA-Z0-9_-]/g, (character) => `\\${character}`)}`;
      const body = rules
        .filter(([candidate]) => candidate.startsWith(selector))
        .map(([, text]) => text)
        .join('\n');
      const plain = [...body.matchAll(/var\(--([a-z-]+)\)/g)].some(([, token]) => tokens.has(token));
      const channel = /var\(--[a-z-]+-rgb\)/.test(body);
      if (channel || plain) projectColours += 1;
      // `var(--primary)` where `--primary-rgb` exists is the reverted DES-11 form.
      return plain;
    });
    expect(projectColours).toBeGreaterThan(40);
    expect(offToken, 'opacity utilities drawn from a colour, not its -rgb channel token').toEqual([]);
  });

  it('keeps every RGB channel token equal to its colour in every theme', () => {
    const css = readFileSync(resolve(sourceRoot, 'index.css'), 'utf8');
    const blocks = css.split(/\n\s*(?=:root,|html\.light\s*\{)/);
    let pairs = 0;
    const mismatched: string[] = [];
    for (const block of blocks) {
      const hex = new Map<string, string>();
      for (const [, name, value] of block.matchAll(/--([a-z-]+):\s*#([0-9a-fA-F]{6});/g)) hex.set(name, value);
      for (const [, name, r, g, b] of block.matchAll(/--([a-z-]+)-rgb:\s*(\d+) (\d+) (\d+);/g)) {
        const colour = hex.get(name);
        if (colour === undefined) {
          mismatched.push(`${name}: no hex token beside it`);
          continue;
        }
        pairs += 1;
        const channels = [0, 2, 4].map((at) => parseInt(colour.slice(at, at + 2), 16));
        if (channels.join(' ') !== `${r} ${g} ${b}`) mismatched.push(`${name}: #${colour} vs ${r} ${g} ${b}`);
      }
    }
    expect(pairs).toBeGreaterThan(30);
    expect(mismatched).toEqual([]);
  });
});
