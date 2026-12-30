(function () {
  "use strict";

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function createStore(source) {
    var prefix = "\uE000MD";
    while (source.indexOf(prefix) !== -1) prefix += "X";

    var values = [];
    var blockTokens = new Set();

    return {
      add: function (html, isBlock) {
        var token = prefix + values.length + "\uE001";
        values.push(html);
        if (isBlock) blockTokens.add(token);
        return token;
      },
      isBlockToken: function (line) {
        return blockTokens.has(line);
      },
      hasToken: function (text) {
        return text.indexOf(prefix) !== -1;
      },
      restore: function (text) {
        // Restore newest first so placeholders nested inside links resolve too.
        for (var i = values.length - 1; i >= 0; i--) {
          text = text.split(prefix + i + "\uE001").join(values[i]);
        }
        return text;
      }
    };
  }

  function extractFencedCode(source, store) {
    var lines = source.split("\n");
    var out = [];
    var i = 0;

    while (i < lines.length) {
      if (!/^\s*```[^`]*$/.test(lines[i])) {
        out.push(lines[i]);
        i++;
        continue;
      }

      i++;
      var codeLines = [];
      while (i < lines.length) {
        if (/^\s*```\s*$/.test(lines[i])) {
          i++;
          break;
        }
        codeLines.push(lines[i]);
        i++;
      }

      var html = '<pre class="md-pre"><code>' + codeLines.join("\n") + "</code></pre>";
      out.push(store.add(html, true));
    }

    return out.join("\n");
  }

  function extractInlineCode(source, store) {
    return source.replace(/`([^`\n]+)`/g, function (_match, code) {
      return store.add("<code>" + code + "</code>", false);
    });
  }

  function isWordChar(ch) {
    return ch !== "" && /[A-Za-z0-9]/.test(ch);
  }

  // Small delimiter-stack formatter: every emitted tag is closed, and any
  // unmatched opener is rendered back as literal characters.
  function formatEmphasis(text) {
    var pieces = [];
    var stack = [];
    var i = 0;

    while (i < text.length) {
      var ch = text.charAt(i);
      if (ch !== "*" && ch !== "_" && ch !== "~") {
        pieces.push(ch);
        i++;
        continue;
      }

      var run = 1;
      while (i + run < text.length && text.charAt(i + run) === ch) run++;

      var prev = i > 0 ? text.charAt(i - 1) : "";
      var next = i + run < text.length ? text.charAt(i + run) : "";
      var canOpen = next !== "" && !/\s/.test(next);
      var canClose = prev !== "" && !/\s/.test(prev);

      if (ch === "_") {
        canOpen = canOpen && !isWordChar(prev);
        canClose = canClose && !isWordChar(next);
      }

      if (ch === "~" && run < 2) {
        pieces.push(text.slice(i, i + run));
        i += run;
        continue;
      }

      var remaining = run;

      if (canClose) {
        while (remaining > 0 && stack.length > 0) {
          var top = stack[stack.length - 1];
          if (top.char !== ch) break;

          if (top.kind === "del") {
            if (remaining < 2) break;
            stack.pop();
            top.closed = true;
            pieces.push("</del>");
            remaining -= 2;
          } else if (top.kind === "strong") {
            if (remaining < 2) break;
            stack.pop();
            top.closed = true;
            pieces.push("</strong>");
            remaining -= 2;
          } else {
            stack.pop();
            top.closed = true;
            pieces.push("</em>");
            remaining -= 1;
          }
        }
      }

      if (canOpen && remaining > 0) {
        if (ch === "~") {
          while (remaining >= 2) {
            var delMarker = { char: ch, kind: "del", delim: "~~", open: "<del>", closed: false };
            stack.push(delMarker);
            pieces.push(delMarker);
            remaining -= 2;
          }
        } else {
          while (remaining >= 2) {
            var strongMarker = { char: ch, kind: "strong", delim: ch + ch, open: "<strong>", closed: false };
            stack.push(strongMarker);
            pieces.push(strongMarker);
            remaining -= 2;
          }
          if (remaining === 1) {
            var emMarker = { char: ch, kind: "em", delim: ch, open: "<em>", closed: false };
            stack.push(emMarker);
            pieces.push(emMarker);
            remaining -= 1;
          }
        }
      }

      if (remaining > 0) {
        pieces.push(text.slice(i + run - remaining, i + run));
      }
      i += run;
    }

    var html = "";
    for (var p = 0; p < pieces.length; p++) {
      var piece = pieces[p];
      html += typeof piece === "string" ? piece : (piece.closed ? piece.open : piece.delim);
    }
    return html;
  }

  function replaceLinks(text, store) {
    var out = "";
    var i = 0;

    while (i < text.length) {
      if (text.charAt(i) !== "[") {
        out += text.charAt(i);
        i++;
        continue;
      }

      var closeLabel = text.indexOf("](", i + 1);
      if (closeLabel === -1) {
        out += "[";
        i++;
        continue;
      }

      // Match the closing parenthesis, allowing balanced parentheses in URLs.
      var depth = 1;
      var j = closeLabel + 2;
      while (j < text.length) {
        var c = text.charAt(j);
        if (c === "(") {
          depth++;
        } else if (c === ")") {
          depth--;
          if (depth === 0) break;
        }
        j++;
      }

      if (j >= text.length) {
        out += "[";
        i++;
        continue;
      }

      var label = text.slice(i + 1, closeLabel);
      var href = text.slice(closeLabel + 2, j).trim();
      var safe = /^https?:\/\//i.test(href) && !/\s/.test(href) && !store.hasToken(href);

      if (safe) {
        var anchor = '<a href="' + href + '" target="_blank" rel="noopener noreferrer">' +
          formatEmphasis(label) + "</a>";
        out += store.add(anchor, false);
      } else {
        // Unsafe/relative URLs render as plain label text, never as an anchor.
        out += label;
      }

      i = j + 1;
    }

    return out;
  }

  function formatInline(text, store) {
    return formatEmphasis(replaceLinks(text, store));
  }

  function matchHeading(line) {
    var m = /^(#{1,3})[ \t]+(.+)$/.exec(line);
    if (!m) return null;
    var content = m[2].trim();
    if (!content) return null;
    return { level: m[1].length, content: content };
  }

  function matchListLine(line) {
    var m = /^[-*][ \t]+(.*)$/.exec(line);
    if (m) return { type: "ul", content: m[1].trim() };
    m = /^\d+\.[ \t]+(.*)$/.exec(line);
    if (m) return { type: "ol", content: m[1].trim() };
    return null;
  }

  function renderMarkdown(text) {
    var source = text == null ? "" : String(text);
    source = escapeHtml(source.replace(/\r\n?/g, "\n"));

    var store = createStore(source);
    source = extractFencedCode(source, store);
    source = extractInlineCode(source, store);

    var lines = source.split("\n");
    var blocks = [];
    var i = 0;

    while (i < lines.length) {
      var line = lines[i];

      if (line.trim() === "") {
        i++;
        continue;
      }

      if (store.isBlockToken(line)) {
        blocks.push(line);
        i++;
        continue;
      }

      var heading = matchHeading(line);
      if (heading) {
        var tag = "h" + heading.level;
        blocks.push("<" + tag + ' class="md-' + tag + '">' +
          formatInline(heading.content, store) + "</" + tag + ">");
        i++;
        continue;
      }

      var listItem = matchListLine(line);
      if (listItem) {
        var listType = listItem.type;
        var items = [];
        while (i < lines.length) {
          var nextItem = matchListLine(lines[i]);
          if (!nextItem || nextItem.type !== listType) break;
          items.push("<li>" + formatInline(nextItem.content, store) + "</li>");
          i++;
        }
        blocks.push("<" + listType + ">" + items.join("") + "</" + listType + ">");
        continue;
      }

      var paragraphLines = [];
      while (i < lines.length) {
        var current = lines[i];
        if (current.trim() === "") break;
        if (store.isBlockToken(current)) break;
        if (matchHeading(current)) break;
        if (matchListLine(current)) break;
        paragraphLines.push(formatInline(current.trim(), store));
        i++;
      }

      if (paragraphLines.length === 0) {
        // Safety net: always make progress.
        paragraphLines.push(formatInline(lines[i].trim(), store));
        i++;
      }

      blocks.push("<p>" + paragraphLines.join("<br>") + "</p>");
    }

    return store.restore('<div class="md">' + blocks.join("\n") + "</div>");
  }

  if (typeof window !== "undefined") window.renderMarkdown = renderMarkdown;
  if (typeof module !== "undefined" && module.exports) module.exports = renderMarkdown;
})();
