"use strict";

const renderMarkdown = require("../markdown.js");

const cases = [
  {
    name: "bold **text**",
    input: "**bold**",
    check: (out) => out.includes("<strong>bold</strong>") && !out.includes("<em>")
  },
  {
    name: "italic *text*",
    input: "*italic*",
    check: (out) => out.includes("<em>italic</em>") && !out.includes("<strong>")
  },
  {
    name: "strikethrough ~~text~~",
    input: "~~strike~~",
    check: (out) => out.includes("<del>strike</del>")
  },
  {
    name: "inline code escapes HTML",
    input: "`a < b & c`",
    check: (out) => out.includes("<code>a &lt; b &amp; c</code>")
  },
  {
    name: "fenced code escapes <script>",
    input: "```js\n<script>alert(1)</script>\n```",
    check: (out) =>
      out.includes('<pre class="md-pre"><code>&lt;script&gt;alert(1)&lt;/script&gt;</code></pre>') &&
      !out.includes("<script>")
  },
  {
    name: "https link allowed",
    input: "[site](https://example.com/a?b=1)",
    check: (out) =>
      out.includes('<a href="https://example.com/a?b=1" target="_blank" rel="noopener noreferrer">site</a>')
  },
  {
    name: "http link allowed",
    input: "[site](http://example.com)",
    check: (out) => out.includes('<a href="http://example.com"') && out.includes('rel="noopener noreferrer"')
  },
  {
    name: "javascript: link blocked",
    input: "[click](javascript:alert(1))",
    check: (out) => !out.includes("<a ") && !out.includes("javascript:") && out.includes("click")
  },
  {
    name: "unordered list",
    input: "- one\n- two",
    check: (out) => out.includes("<ul><li>one</li><li>two</li></ul>")
  },
  {
    name: "ordered list",
    input: "1. first\n2. second",
    check: (out) => out.includes("<ol><li>first</li><li>second</li></ol>")
  },
  {
    name: "headings h1-h3",
    input: "# One\n## Two\n### Three",
    check: (out) =>
      out.includes('<h1 class="md-h1">One</h1>') &&
      out.includes('<h2 class="md-h2">Two</h2>') &&
      out.includes('<h3 class="md-h3">Three</h3>')
  },
  {
    name: "XSS img onerror escaped",
    input: '<img src=x onerror=alert(1)>',
    check: (out) => {
      const textOnly = out.replace(/<\/?[a-z][^>]*>/gi, "");
      return out.includes("&lt;img src=x onerror=alert(1)&gt;") &&
        !out.includes("<img") && !textOnly.includes("<");
    }
  },
  {
    name: "unclosed fence renders as code block",
    input: "```\nplain text\nmore text",
    check: (out) =>
      out.includes('<pre class="md-pre"><code>plain text\nmore text</code></pre>')
  },
  {
    name: "dangling ** stays literal",
    input: "hello **world",
    check: (out) =>
      out.includes("<p>hello **world</p>") &&
      !out.includes("<strong>") &&
      !out.includes("</strong>")
  },
  {
    name: "single-line ``` fence",
    input: "```",
    check: (out) => out.includes('<pre class="md-pre"><code></code></pre>')
  },
  {
    name: "multiline paragraph with blank line",
    input: "line1\nline2\n\nline3",
    check: (out) =>
      out.includes("<p>line1<br>line2</p>") &&
      out.includes("<p>line3</p>")
  }
];

let passed = 0;
let failed = 0;

for (const testCase of cases) {
  let ok = false;
  let detail = "";
  try {
    const out = renderMarkdown(testCase.input);
    ok = typeof out === "string" && testCase.check(out);
    if (!ok) detail = "output=" + JSON.stringify(out);
  } catch (err) {
    detail = "threw " + (err && err.message ? err.message : String(err));
  }
  if (ok) passed++;
  else failed++;
  console.log((ok ? "PASS" : "FAIL") + ": " + testCase.name + (detail ? " -- " + detail : ""));
}

console.log("\nRESULT: " + passed + " passed, " + failed + " failed (total " + cases.length + ")");
process.exit(failed ? 1 : 0);
