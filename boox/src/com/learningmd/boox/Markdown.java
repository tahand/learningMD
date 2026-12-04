package com.learningmd.boox;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * A small GitHub-flavoured Markdown to HTML renderer with no dependencies.
 * Covers what LearningMD writes: headings, emphasis, lists, task lists,
 * tables, fenced/indented code, block quotes, images, links, footnotes,
 * horizontal rules and inline HTML.
 */
public final class Markdown {

    public static String toHtml(String src) {
        return new Markdown().render(src);
    }

    // ---- block patterns ----
    private static final Pattern HEADING = Pattern.compile("^ {0,3}(#{1,6})(?:[ \\t]+(.*?))?(?:[ \\t]+#+)?[ \\t]*$");
    private static final Pattern FENCE = Pattern.compile("^( {0,3})(`{3,}|~{3,})[ \\t]*([^`\\s]*).*$");
    private static final Pattern HR = Pattern.compile("^ {0,3}(?:(?:\\*[ \\t]*){3,}|(?:-[ \\t]*){3,}|(?:_[ \\t]*){3,})$");
    private static final Pattern QUOTE = Pattern.compile("^ {0,3}> ?(.*)$");
    private static final Pattern UL = Pattern.compile("^( *)([-*+])(?:( +)(.*))?$");
    private static final Pattern OL = Pattern.compile("^( *)(\\d{1,9})([.)])(?:( +)(.*))?$");
    private static final Pattern TASK = Pattern.compile("^\\[([ xX])\\][ \\t]+(.*)$", Pattern.DOTALL);
    private static final Pattern TABLE_SEP = Pattern.compile("^ *\\|? *:?-+:? *(?:\\| *:?-+:? *)*\\|? *$");
    private static final Pattern FOOTNOTE_DEF = Pattern.compile("^ {0,3}\\[\\^([^\\]]+)\\]:[ \\t]*(.*)$");
    private static final Pattern HTML_BLOCK = Pattern.compile("^ {0,3}<(?:/?[A-Za-z][A-Za-z0-9-]*(?:[\\s/>]|$)|!--)");
    private static final Pattern SETEXT = Pattern.compile("^ {0,3}(=+|-+)[ \\t]*$");

    // ---- inline patterns ----
    private static final Pattern HARD_BREAK = Pattern.compile("(?: {2,}|\\\\)\\n");
    private static final Pattern ESCAPED = Pattern.compile("\\\\([!-/:-@\\[-`{-~])");
    private static final Pattern CODE_SPAN = Pattern.compile("(`+)(.+?)(?<!`)\\1(?!`)", Pattern.DOTALL);
    private static final Pattern AUTOLINK = Pattern.compile("<((?:https?|ftp|mailto):[^\\s<>]+)>");
    private static final Pattern RAW_HTML = Pattern.compile(
            "<!--.*?-->|</?[A-Za-z][A-Za-z0-9-]*(?:\\s+[A-Za-z_:][\\w:.-]*(?:\\s*=\\s*(?:\"[^\"]*\"|'[^']*'|[^\\s\"'=<>`]+))?)*\\s*/?>",
            Pattern.DOTALL);
    private static final Pattern AMP = Pattern.compile("&(?!#?[A-Za-z0-9]+;)");
    private static final Pattern BARE_URL = Pattern.compile(
            "(?<![\\w/\"'=(\\[])(https?://[^\\s<>\\u0000\\u0001]*[^\\s<>\\u0000\\u0001.,;:!?)\\]'\"*_])");
    private static final String TARGET =
            "\\s*(?:&lt;(.*?)&gt;|((?:[^()\\s]|\\([^()\\s]*\\))+))(?:\\s+(?:\"[^\"]*\"|'[^']*'|\\([^)]*\\)))?\\s*";
    private static final Pattern IMAGE = Pattern.compile("!\\[([^\\]]*)\\]\\(" + TARGET + "\\)");
    private static final Pattern LINK = Pattern.compile("\\[((?:[^\\[\\]]|\\[[^\\]]*\\])*)\\]\\(" + TARGET + "\\)");
    private static final Pattern FOOTNOTE_REF = Pattern.compile("\\[\\^([^\\]\\s]+)\\](?!:)");
    private static final Pattern STRONG_EM = Pattern.compile("\\*\\*\\*(?=\\S)(.+?)(?<=\\S)\\*\\*\\*", Pattern.DOTALL);
    private static final Pattern STRONG = Pattern.compile("\\*\\*(?=\\S)(.+?)(?<=\\S)\\*\\*", Pattern.DOTALL);
    private static final Pattern STRONG_U = Pattern.compile("(?<!\\w)__(?=\\S)(.+?)(?<=\\S)__(?!\\w)", Pattern.DOTALL);
    private static final Pattern EM = Pattern.compile("\\*(?=[^\\s*])(.+?)(?<=[^\\s*])\\*", Pattern.DOTALL);
    private static final Pattern EM_U = Pattern.compile("(?<!\\w)_(?=[^\\s_])(.+?)(?<=[^\\s_])_(?!\\w)", Pattern.DOTALL);
    private static final Pattern DEL = Pattern.compile("~~(?=\\S)(.+?)(?<=\\S)~~", Pattern.DOTALL);
    private static final Pattern PLACEHOLDER = Pattern.compile("\\u0000(\\d+)\\u0001");

    private final List<String> stash = new ArrayList<>();
    private final Set<String> ids = new HashSet<>();
    /** The document's own lines; blocks found directly in them get a data-l source range. */
    private List<String> topLines;

    private Markdown() {}

    /**
     * Splits text into lines the same way the renderer does, so the line
     * numbers in data-l="first-last" attributes index into this list.
     */
    public static List<String> lines(String src) {
        if (src.startsWith("\uFEFF")) src = src.substring(1);
        String norm = src.replace("\r\n", "\n").replace('\r', '\n');
        return new ArrayList<>(java.util.Arrays.asList(norm.split("\n", -1)));
    }

    private String render(String src) {
        List<String> lines = new ArrayList<>();
        for (String l : lines(src)) lines.add(expandTabs(l));
        topLines = lines;
        StringBuilder out = new StringBuilder();
        blocks(lines, out, false);
        return out.toString();
    }

    private static String range(int first, int last) {
        return " data-l=\"" + first + "-" + last + "\"";
    }

    // ------------------------------------------------------------------ blocks

    private void blocks(List<String> L, StringBuilder out, boolean tight) {
        int n = L.size();
        int i = 0;
        final boolean top = L == topLines;
        while (i < n) {
            String line = L.get(i);
            if (isBlank(line)) { i++; continue; }
            Matcher m;

            if ((m = FENCE.matcher(line)).matches()) {
                String fence = m.group(2);
                int indent = m.group(1).length();
                String lang = m.group(3);
                StringBuilder code = new StringBuilder();
                i++;
                while (i < n) {
                    String t = L.get(i).trim();
                    if (t.length() >= fence.length() && allChar(t, fence.charAt(0))) { i++; break; }
                    code.append(stripIndent(L.get(i), indent)).append('\n');
                    i++;
                }
                out.append("<pre><code");
                if (!lang.isEmpty()) out.append(" class=\"language-").append(esc(lang)).append('"');
                out.append('>').append(esc(code.toString())).append("</code></pre>\n");
                continue;
            }

            if ((m = HEADING.matcher(line)).matches()) {
                heading(out, m.group(1).length(), m.group(2) == null ? "" : m.group(2),
                        top ? range(i, i) : "");
                i++;
                continue;
            }

            if (HR.matcher(line).matches()) {
                out.append("<hr>\n");
                i++;
                continue;
            }

            if (QUOTE.matcher(line).matches()) {
                List<String> q = new ArrayList<>();
                while (i < n && !isBlank(L.get(i))) {
                    Matcher qm = QUOTE.matcher(L.get(i));
                    q.add(qm.matches() ? qm.group(1) : L.get(i));
                    i++;
                }
                out.append("<blockquote>\n");
                blocks(q, out, false);
                out.append("</blockquote>\n");
                continue;
            }

            if (line.indexOf('|') >= 0 && i + 1 < n && L.get(i + 1).indexOf('|') >= 0
                    && L.get(i + 1).indexOf('-') >= 0 && TABLE_SEP.matcher(L.get(i + 1)).matches()) {
                i = table(L, i, out);
                continue;
            }

            if (listMatcher(line) != null && indent(line) <= 3) {
                i = list(L, i, out);
                continue;
            }

            if ((m = FOOTNOTE_DEF.matcher(line)).matches()) {
                String id = m.group(1);
                StringBuilder t = new StringBuilder(m.group(2));
                i++;
                while (i < n && !isBlank(L.get(i)) && !FOOTNOTE_DEF.matcher(L.get(i)).matches()
                        && (indent(L.get(i)) >= 4 || !startsBlock(L.get(i)))) {
                    t.append('\n').append(L.get(i).trim());
                    i++;
                }
                String aid = slugify("fn-" + id);
                out.append("<div class=\"footnote\" id=\"").append(aid).append("\"><sup>")
                        .append(esc(id)).append("</sup> ").append(inline(t.toString()))
                        .append("</div>\n");
                continue;
            }

            if (line.startsWith("    ")) {
                List<String> buf = new ArrayList<>();
                while (i < n && (isBlank(L.get(i)) || L.get(i).startsWith("    "))) {
                    buf.add(stripIndent(L.get(i), 4));
                    i++;
                }
                while (!buf.isEmpty() && isBlank(buf.get(buf.size() - 1))) buf.remove(buf.size() - 1);
                StringBuilder code = new StringBuilder();
                for (String b : buf) code.append(b).append('\n');
                out.append("<pre><code>").append(esc(code.toString())).append("</code></pre>\n");
                continue;
            }

            if (HTML_BLOCK.matcher(line).find()) {
                while (i < n && !isBlank(L.get(i))) {
                    out.append(L.get(i)).append('\n');
                    i++;
                }
                continue;
            }

            // Paragraph (or setext heading)
            final int first = i;
            List<String> para = new ArrayList<>();
            para.add(line.trim());
            i++;
            boolean done = false;
            while (i < n) {
                String l = L.get(i);
                if (isBlank(l)) break;
                Matcher sm = SETEXT.matcher(l);
                if (sm.matches()) {
                    heading(out, sm.group(1).charAt(0) == '=' ? 1 : 2, join(para),
                            top ? range(first, i) : "");
                    i++;
                    done = true;
                    break;
                }
                if (startsBlock(l)) break;
                para.add(stripLeading(l));
                i++;
            }
            if (!done) {
                String html = inline(join(para));
                if (tight) out.append(html).append('\n');
                else out.append("<p").append(top ? range(first, i - 1) : "").append('>')
                        .append(html).append("</p>\n");
            }
        }
    }

    private boolean startsBlock(String l) {
        if (FENCE.matcher(l).matches() || HEADING.matcher(l).matches() || HR.matcher(l).matches()
                || QUOTE.matcher(l).matches() || FOOTNOTE_DEF.matcher(l).matches()) return true;
        if (indent(l) > 3) return false;
        Matcher m = UL.matcher(l);
        if (m.matches() && m.group(4) != null && !m.group(4).trim().isEmpty()) return true;
        m = OL.matcher(l);
        return m.matches() && m.group(2).equals("1") && m.group(5) != null && !m.group(5).trim().isEmpty();
    }

    private void heading(StringBuilder out, int level, String text, String attrs) {
        String id = slugify(text);
        String unique = id;
        for (int k = 1; ids.contains(unique); k++) unique = id + "-" + k;
        ids.add(unique);
        out.append("<h").append(level).append(" id=\"").append(unique).append('"').append(attrs).append('>')
                .append(inline(text.trim())).append("</h").append(level).append(">\n");
    }

    private int table(List<String> L, int i, StringBuilder out) {
        List<String> head = cells(L.get(i));
        List<String> sep = cells(L.get(i + 1));
        String[] align = new String[head.size()];
        for (int c = 0; c < align.length; c++) {
            String s = c < sep.size() ? sep.get(c).trim() : "";
            boolean left = s.startsWith(":"), right = s.endsWith(":");
            align[c] = left && right ? "center" : right ? "right" : left ? "left" : null;
        }
        out.append("<div class=\"table-wrap\"><table>\n<thead><tr>");
        for (int c = 0; c < head.size(); c++) cell(out, "th", head.get(c), align[c]);
        out.append("</tr></thead>\n<tbody>\n");
        i += 2;
        while (i < L.size() && !isBlank(L.get(i)) && L.get(i).indexOf('|') >= 0) {
            List<String> row = cells(L.get(i));
            out.append("<tr>");
            for (int c = 0; c < head.size(); c++) cell(out, "td", c < row.size() ? row.get(c) : "", align[c]);
            out.append("</tr>\n");
            i++;
        }
        out.append("</tbody></table></div>\n");
        return i;
    }

    private void cell(StringBuilder out, String tag, String text, String align) {
        out.append('<').append(tag);
        if (align != null) out.append(" style=\"text-align:").append(align).append('"');
        out.append('>').append(inline(text.trim())).append("</").append(tag).append('>');
    }

    private static List<String> cells(String row) {
        String t = row.trim();
        if (t.startsWith("|")) t = t.substring(1);
        if (t.endsWith("|") && !t.endsWith("\\|")) t = t.substring(0, t.length() - 1);
        List<String> cells = new ArrayList<>();
        StringBuilder cur = new StringBuilder();
        boolean inCode = false;
        for (int k = 0; k < t.length(); k++) {
            char ch = t.charAt(k);
            if (ch == '\\' && k + 1 < t.length() && t.charAt(k + 1) == '|') {
                cur.append("\\|");
                k++;
            } else if (ch == '`') {
                inCode = !inCode;
                cur.append(ch);
            } else if (ch == '|' && !inCode) {
                cells.add(cur.toString());
                cur.setLength(0);
            } else {
                cur.append(ch);
            }
        }
        cells.add(cur.toString());
        return cells;
    }

    private int list(List<String> L, int i, StringBuilder out) {
        int n = L.size();
        Matcher first = listMatcher(L.get(i));
        boolean ordered = first.pattern() == OL;
        int start = ordered ? parseIntSafe(first.group(2)) : 1;
        int baseIndent = indent(L.get(i));
        List<List<String>> items = new ArrayList<>();
        List<String> cur = null;
        int contentIndent = 0;
        boolean loose = false;
        boolean pendingBlank = false;

        while (i < n) {
            String l = L.get(i);
            if (isBlank(l)) {
                int j = i + 1;
                while (j < n && isBlank(L.get(j))) j++;
                if (j >= n) break;
                String nx = L.get(j);
                Matcher nm = listMatcher(nx);
                boolean sibling = nm != null && (nm.pattern() == OL) == ordered && indent(nx) <= baseIndent + 1
                        && !HR.matcher(nx).matches();
                if (indent(nx) > baseIndent + 1 || sibling) {
                    pendingBlank = true;
                    i = j;
                    continue;
                }
                break;
            }
            int ind = indent(l);
            Matcher m = listMatcher(l);
            if (m != null && ind <= baseIndent + 1 && !HR.matcher(l).matches()) {
                if ((m.pattern() == OL) != ordered) break;
                if (cur != null && pendingBlank) loose = true;
                cur = new ArrayList<>();
                items.add(cur);
                String marker = ordered ? m.group(2) + m.group(3) : m.group(2);
                String spaces = m.group(ordered ? 4 : 3);
                String content = m.group(ordered ? 5 : 4);
                if (content == null) { content = ""; spaces = " "; }
                int sp = spaces.length();
                if (sp > 4) { content = spaces.substring(1) + content; sp = 1; }
                contentIndent = ind + marker.length() + sp;
                cur.add(content);
                pendingBlank = false;
                i++;
                continue;
            }
            if (cur == null) break;
            if (ind > baseIndent + 1) {
                if (pendingBlank) {
                    cur.add("");
                    if (listMatcher(stripIndent(l, Math.min(ind, contentIndent))) == null) loose = true;
                }
                cur.add(stripIndent(l, Math.min(ind, contentIndent)));
                pendingBlank = false;
                i++;
                continue;
            }
            if (!pendingBlank && !startsBlock(l)) {
                cur.add(l.trim());
                i++;
                continue;
            }
            break;
        }

        String tag = ordered ? "ol" : "ul";
        out.append('<').append(tag);
        if (ordered && start != 1) out.append(" start=\"").append(start).append('"');
        out.append(">\n");
        for (List<String> it : items) {
            Matcher tm = TASK.matcher(it.get(0));
            if (tm.matches()) {
                it.set(0, tm.group(2));
                out.append("<li class=\"task\"><input type=\"checkbox\" disabled")
                        .append(tm.group(1).equals(" ") ? "" : " checked").append("> ");
            } else {
                out.append("<li>");
            }
            StringBuilder inner = new StringBuilder();
            blocks(it, inner, !loose);
            int len = inner.length();
            while (len > 0 && inner.charAt(len - 1) == '\n') len--;
            out.append(inner, 0, len).append("</li>\n");
        }
        out.append("</").append(tag).append(">\n");
        return i;
    }

    private static Matcher listMatcher(String l) {
        if (HR.matcher(l).matches()) return null;
        Matcher m = UL.matcher(l);
        if (m.matches()) return m;
        m = OL.matcher(l);
        if (m.matches()) return m;
        return null;
    }

    // ------------------------------------------------------------------ inline

    private interface Fn { String apply(Matcher m); }

    private static String sub(Pattern p, String s, Fn f) {
        Matcher m = p.matcher(s);
        if (!m.find()) return s;
        StringBuilder b = new StringBuilder();
        int last = 0;
        do {
            b.append(s, last, m.start()).append(f.apply(m));
            last = m.end();
        } while (m.find());
        b.append(s, last, s.length());
        return b.toString();
    }

    private String keep(String html) {
        stash.add(html);
        return "\u0000" + (stash.size() - 1) + "\u0001";
    }

    private String inline(String s) {
        s = sub(HARD_BREAK, s, m -> keep("<br>") + "\n");
        s = sub(ESCAPED, s, m -> keep(esc(m.group(1))));
        s = sub(CODE_SPAN, s, m -> keep("<code>" + esc(trimCode(m.group(2))) + "</code>"));
        s = sub(AUTOLINK, s, m -> keep("<a href=\"" + attr(esc(m.group(1))) + "\">" + esc(m.group(1)) + "</a>"));
        s = sub(RAW_HTML, s, m -> keep(m.group()));
        s = AMP.matcher(s).replaceAll("&amp;");
        s = s.replace("<", "&lt;").replace(">", "&gt;");
        s = sub(BARE_URL, s, m -> keep("<a href=\"" + attr(m.group(1)) + "\">" + m.group(1) + "</a>"));
        s = sub(IMAGE, s, m -> {
            String src = m.group(2) != null ? m.group(2) : m.group(3);
            return keep("<img src=\"" + attr(src) + "\" alt=\"" + attr(m.group(1)) + "\">");
        });
        s = sub(FOOTNOTE_REF, s, m -> keep("<sup><a href=\"#" + slugify("fn-" + m.group(1)) + "\">"
                + esc(m.group(1)) + "</a></sup>"));
        s = sub(LINK, s, m -> {
            String href = m.group(2) != null ? m.group(2) : m.group(3);
            return keep("<a href=\"" + attr(href) + "\">") + m.group(1) + keep("</a>");
        });
        s = sub(STRONG_EM, s, m -> "<strong><em>" + m.group(1) + "</em></strong>");
        s = sub(STRONG, s, m -> "<strong>" + m.group(1) + "</strong>");
        s = sub(STRONG_U, s, m -> "<strong>" + m.group(1) + "</strong>");
        s = sub(EM, s, m -> "<em>" + m.group(1) + "</em>");
        s = sub(EM_U, s, m -> "<em>" + m.group(1) + "</em>");
        s = sub(DEL, s, m -> "<del>" + m.group(1) + "</del>");
        for (int k = 0; k < 8 && s.indexOf('\u0000') >= 0; k++) {
            s = sub(PLACEHOLDER, s, m -> stash.get(Integer.parseInt(m.group(1))));
        }
        return s;
    }

    // ------------------------------------------------------------------ helpers

    private static String trimCode(String s) {
        String t = s.replace('\n', ' ');
        if (t.length() > 2 && t.startsWith(" ") && t.endsWith(" ") && !t.trim().isEmpty()) {
            t = t.substring(1, t.length() - 1);
        }
        return t;
    }

    static String esc(String s) {
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;");
    }

    private static String attr(String s) {
        return s.replace("\"", "&quot;");
    }

    private static String slugify(String text) {
        String t = text.replaceAll("<[^>]*>", "").toLowerCase(Locale.ROOT).trim();
        StringBuilder b = new StringBuilder();
        for (int k = 0; k < t.length(); k++) {
            char ch = t.charAt(k);
            if (Character.isLetterOrDigit(ch) || ch == '-' || ch == '_') b.append(ch);
            else if (Character.isWhitespace(ch)) b.append('-');
        }
        return b.length() == 0 ? "section" : b.toString();
    }

    private static boolean isBlank(String s) {
        return s.trim().isEmpty();
    }

    private static boolean allChar(String s, char c) {
        for (int k = 0; k < s.length(); k++) if (s.charAt(k) != c) return false;
        return true;
    }

    private static int indent(String s) {
        int k = 0;
        while (k < s.length() && s.charAt(k) == ' ') k++;
        return k;
    }

    private static String stripIndent(String s, int max) {
        int k = 0;
        while (k < max && k < s.length() && s.charAt(k) == ' ') k++;
        return s.substring(k);
    }

    private static String stripLeading(String s) {
        return s.substring(indent(s));
    }

    private static String join(List<String> lines) {
        StringBuilder b = new StringBuilder();
        for (int k = 0; k < lines.size(); k++) {
            if (k > 0) b.append('\n');
            b.append(lines.get(k));
        }
        // trailing spaces on the last line are not a hard break
        int len = b.length();
        while (len > 0 && b.charAt(len - 1) == ' ') len--;
        b.setLength(len);
        return b.toString();
    }

    private static String expandTabs(String l) {
        if (l.indexOf('\t') < 0) return l;
        StringBuilder b = new StringBuilder();
        for (int k = 0; k < l.length(); k++) {
            char c = l.charAt(k);
            if (c == '\t') {
                do b.append(' '); while (b.length() % 4 != 0);
            } else {
                b.append(c);
            }
        }
        return b.toString();
    }

    private static int parseIntSafe(String s) {
        try { return Integer.parseInt(s); } catch (NumberFormatException e) { return 1; }
    }
}
