package com.learningmd.boox;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.JavascriptInterface;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.File;
import java.io.IOException;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.List;

/** Reads a note as formatted text, and edits its Markdown. */
public class ViewerActivity extends Activity {

    static final String EXTRA_PATH = "path";
    static final String EXTRA_EDIT = "edit";

    private static final String CSS =
            "body{font-family:sans-serif;font-size:18px;line-height:1.55;color:#000;background:#fff;"
            + "margin:0;padding:12px 22px 80px 52px;word-wrap:break-word;overflow-wrap:break-word}"
            + "h1,h2,h3,h4,h5,h6{line-height:1.25;margin:1.1em 0 .5em}"
            + "h1{font-size:1.7em;border-bottom:2px solid #000;padding-bottom:.2em}"
            + "h2{font-size:1.4em;border-bottom:1px solid #666;padding-bottom:.15em}"
            + "h3{font-size:1.2em}h4,h5,h6{font-size:1.05em}"
            + "p{margin:.6em 0}a{color:#0645ad}"
            + "code{font-family:monospace;font-size:.92em;background:#eee;padding:.1em .3em;border-radius:3px}"
            + "pre{background:#f3f3f3;border:1px solid #999;padding:10px 12px;overflow-x:auto;line-height:1.35}"
            + "pre code{background:none;padding:0;font-size:.86em}"
            + "blockquote{margin:.8em 0;padding:.1em 1em;border-left:4px solid #444}"
            + ".table-wrap{overflow-x:auto}table{border-collapse:collapse;margin:.8em 0}"
            + "th,td{border:1px solid #555;padding:5px 9px;vertical-align:top}th{background:#e6e6e6}"
            + "img{max-width:100%;height:auto}hr{border:0;border-top:2px solid #000;margin:1.4em 0}"
            + "li{margin:.25em 0}li.task{list-style:none}li.task input{margin-left:-1.4em}"
            + ".footnote{font-size:.9em;margin:.35em 0}"
            + "[data-l]{position:relative}"
            + ".x{position:absolute;left:-42px;top:0;width:32px;height:32px;line-height:30px;text-align:center;"
            + "font:22px/30px sans-serif;font-weight:normal;color:#666;border:1px solid #aaa;border-radius:50%;"
            + "background:#fff;-webkit-user-select:none;user-select:none}";

    /** Puts a delete button in the margin beside every top-level paragraph and heading. */
    private static final String SCRIPT =
            "(function(){var els=document.querySelectorAll('[data-l]');"
            + "for(var i=0;i<els.length;i++){(function(el){var b=document.createElement('span');"
            + "b.className='x';b.textContent='×';b.onclick=function(ev){ev.preventDefault();"
            + "ev.stopPropagation();b.style.color='#000';app.del(el.getAttribute('data-l'),"
            + "Math.round(window.scrollY));};el.insertBefore(b,el.firstChild);})(els[i]);}})();";

    /** Earlier versions of the note, newest first, with the scroll position to return to. */
    private final Deque<String[]> undo = new ArrayDeque<>();
    private int pendingScroll = -1;
    private Button undoBtn;

    private File root;
    private File file;
    private String text = "";
    private long mtime;
    private boolean crlf;
    private boolean editing;

    private WebView web;
    private EditText editor;
    private LinearLayout viewBar, editBar, pageBar;
    private TextView viewTitle, editTitle;
    private Button prevBtn, nextBtn;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        root = Library.root();

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(Color.WHITE);

        viewBar = Ui.bar(this);
        viewBar.addView(Ui.button(this, "‹ Library", v -> finish()));
        viewTitle = Ui.title(this);
        viewBar.addView(viewTitle);
        prevBtn = Ui.button(this, "◀ Prev", v -> step(-1));
        nextBtn = Ui.button(this, "Next ▶", v -> step(1));
        viewBar.addView(prevBtn);
        viewBar.addView(nextBtn);
        viewBar.addView(Ui.button(this, "Edit", v -> startEdit()));
        page.addView(viewBar);

        editBar = Ui.bar(this);
        editBar.addView(Ui.button(this, "Cancel", v -> cancelEdit()));
        editTitle = Ui.title(this);
        editBar.addView(editTitle);
        editBar.addView(Ui.button(this, "Save", v -> save(null)));
        editBar.addView(Ui.button(this, "Done", v -> {
            if (dirty()) save(this::endEdit);
            else endEdit();
        }));
        page.addView(editBar);
        page.addView(Ui.rule(this));

        FrameLayout body = new FrameLayout(this);
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setAllowFileAccess(true);
        s.setBuiltInZoomControls(true);
        s.setDisplayZoomControls(false);
        s.setTextZoom(prefs().getInt("zoom", 100));
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return followLink(url);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (pendingScroll >= 0) {
                    view.evaluateJavascript("window.scrollTo(0," + pendingScroll + ");", null);
                    pendingScroll = -1;
                }
            }
        });
        web.addJavascriptInterface(new Bridge(), "app");
        body.addView(web);

        editor = new EditText(this);
        editor.setGravity(Gravity.TOP | Gravity.START);
        editor.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE
                | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        editor.setSingleLine(false);
        editor.setHorizontallyScrolling(false);
        editor.setTypeface(Typeface.MONOSPACE);
        editor.setTextSize(17);
        editor.setTextColor(Color.BLACK);
        editor.setBackgroundColor(Color.WHITE);
        int p = Ui.dp(this, 14);
        editor.setPadding(p, p, p, p);
        body.addView(editor);
        page.addView(body, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        pageBar = Ui.bar(this);
        Button smaller = Ui.button(this, "A−", v -> zoom(-10));
        Button bigger = Ui.button(this, "A+", v -> zoom(10));
        Button up = Ui.button(this, "▲ Page up", v -> page(-1));
        Button down = Ui.button(this, "▼ Page down", v -> page(1));
        up.setLayoutParams(weighted(up));
        down.setLayoutParams(weighted(down));
        undoBtn = Ui.button(this, "Undo", v -> undoDelete());
        undoBtn.setVisibility(View.GONE);
        pageBar.addView(undoBtn);
        pageBar.addView(smaller);
        pageBar.addView(bigger);
        pageBar.addView(up);
        pageBar.addView(down);
        page.addView(Ui.rule(this));
        page.addView(pageBar);

        setContentView(page);

        String path = getIntent().getStringExtra(EXTRA_PATH);
        if (path == null) { finish(); return; }
        load(new File(path));
        showMode(false);
        if (getIntent().getBooleanExtra(EXTRA_EDIT, false)) startEdit();
    }

    private LinearLayout.LayoutParams weighted(View v) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                (LinearLayout.LayoutParams) v.getLayoutParams());
        lp.width = 0;
        lp.weight = 1f;
        return lp;
    }

    private SharedPreferences prefs() {
        return getSharedPreferences("learningmd", MODE_PRIVATE);
    }

    // ---------------------------------------------------------------- reading

    private void load(File f) {
        file = f;
        clearUndo();
        try {
            text = Library.read(f);
        } catch (IOException e) {
            text = "";
            Ui.toast(this, "Couldn't open the note: " + e.getMessage());
        }
        crlf = text.contains("\r\n");
        mtime = f.lastModified();
        String name = Library.displayName(f);
        viewTitle.setText(name);
        editTitle.setText("Editing: " + name);
        updateNav();
        render();
    }

    private void render() {
        String html = "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
                + "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                + "<style>" + CSS + "</style></head><body>"
                + Markdown.toHtml(text) + "<script>" + SCRIPT + "</script></body></html>";
        String base = Uri.fromFile(file.getParentFile()).toString() + "/";
        web.loadDataWithBaseURL(base, html, "text/html", "UTF-8", null);
    }

    private List<File> notes() {
        if (Library.isInside(file, root)) return Library.allNotes(root);
        return Library.allNotes(file.getParentFile());
    }

    private void updateNav() {
        List<File> all = notes();
        int i = all.indexOf(file);
        Ui.enable(prevBtn, i > 0);
        Ui.enable(nextBtn, i >= 0 && i < all.size() - 1);
    }

    private void step(int delta) {
        List<File> all = notes();
        int i = all.indexOf(file);
        if (i < 0) return;
        int j = i + delta;
        if (j >= 0 && j < all.size()) load(all.get(j));
    }

    private void page(int dir) {
        web.evaluateJavascript("window.scrollBy(0," + dir + "*Math.round(window.innerHeight*0.9));", null);
    }

    private void zoom(int delta) {
        int z = Math.max(60, Math.min(250, web.getSettings().getTextZoom() + delta));
        web.getSettings().setTextZoom(z);
        prefs().edit().putInt("zoom", z).apply();
    }

    private boolean followLink(String url) {
        Uri u = Uri.parse(url);
        if ("file".equals(u.getScheme())) {
            String path = u.getPath();
            String frag = u.getFragment();
            File target = path == null ? null : new File(path);
            if (target != null && target.isFile() && Library.isMd(target)) {
                if (!target.equals(file)) load(target);
            } else if (frag != null) {
                web.evaluateJavascript("var e=document.getElementById(" + jsString(frag)
                        + ");if(e)e.scrollIntoView();", null);
            }
            return true;
        }
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, u));
        } catch (Exception e) {
            Ui.toast(this, "No app can open this link.");
        }
        return true;
    }

    private static String jsString(String s) {
        return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'";
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (!editing) {
            if (keyCode == KeyEvent.KEYCODE_VOLUME_DOWN || keyCode == KeyEvent.KEYCODE_PAGE_DOWN) {
                page(1);
                return true;
            }
            if (keyCode == KeyEvent.KEYCODE_VOLUME_UP || keyCode == KeyEvent.KEYCODE_PAGE_UP) {
                page(-1);
                return true;
            }
        }
        return super.onKeyDown(keyCode, event);
    }

    // ---------------------------------------------------------------- editing

    private void showMode(boolean edit) {
        editing = edit;
        viewBar.setVisibility(edit ? View.GONE : View.VISIBLE);
        pageBar.setVisibility(edit ? View.GONE : View.VISIBLE);
        web.setVisibility(edit ? View.GONE : View.VISIBLE);
        editBar.setVisibility(edit ? View.VISIBLE : View.GONE);
        editor.setVisibility(edit ? View.VISIBLE : View.GONE);
    }

    private String plainText() {
        return text.replace("\r\n", "\n");
    }

    private void startEdit() {
        clearUndo();
        editor.setText(plainText());
        editor.setSelection(editor.getText().length());
        showMode(true);
        editor.requestFocus();
    }

    private boolean dirty() {
        return editing && !editor.getText().toString().equals(plainText());
    }

    private void endEdit() {
        showMode(false);
        render();
    }

    private void cancelEdit() {
        if (dirty()) {
            Ui.confirm(this, "Discard changes?", "Your changes to this note haven't been saved.",
                    "Discard", this::endEdit);
        } else {
            endEdit();
        }
    }

    private boolean changedOnDisk() {
        return file.exists() && file.lastModified() != mtime;
    }

    private void save(final Runnable after) {
        final String s = editor.getText().toString();
        if (changedOnDisk()) {
            Ui.confirm(this, "Note changed elsewhere",
                    "This note was changed after you opened it (for example, a newer copy was copied "
                            + "over from your PC). Overwrite it with your version?",
                    "Overwrite", () -> writeNote(s, after));
        } else {
            writeNote(s, after);
        }
    }

    private boolean writeNote(String s, Runnable after) {
        String out = crlf ? s.replace("\n", "\r\n") : s;
        try {
            Library.write(file, out);
        } catch (IOException e) {
            Ui.toast(this, "Couldn't save: " + e.getMessage());
            return false;
        }
        text = out;
        mtime = file.lastModified();
        Library.scan(this, file.getAbsolutePath());
        if (after != null) after.run();
        else Ui.toast(this, "Saved");
        return true;
    }

    // ---------------------------------------------------------------- quick delete

    /** Called from the page when a margin × is tapped. Runs on a WebView thread. */
    private final class Bridge {
        @JavascriptInterface
        public void del(final String range, final int scrollY) {
            runOnUiThread(() -> deleteBlock(range, scrollY));
        }
    }

    private void deleteBlock(String range, int scrollY) {
        if (editing || file == null) return;
        if (changedOnDisk()) {
            load(file);
            Ui.toast(this, "This note was updated from another device. It has been reloaded - tap × again.");
            return;
        }
        int first, last;
        try {
            String[] p = range.split("-");
            first = Integer.parseInt(p[0]);
            last = Integer.parseInt(p[1]);
        } catch (Exception e) {
            return;
        }
        List<String> lines = Markdown.lines(text);
        if (first < 0 || last < first || last >= lines.size()) return;
        for (int k = last; k >= first; k--) lines.remove(k);
        // Don't leave two blank lines where the block was.
        if (first < lines.size() && lines.get(first).trim().isEmpty()
                && (first == 0 || lines.get(first - 1).trim().isEmpty())) {
            lines.remove(first);
        }
        StringBuilder b = new StringBuilder(text.startsWith("﻿") ? "﻿" : "");
        for (int k = 0; k < lines.size(); k++) {
            if (k > 0) b.append('\n');
            b.append(lines.get(k));
        }
        final String before = text;
        if (writeNote(b.toString(), () -> { })) {
            undo.push(new String[]{before, String.valueOf(scrollY)});
            showUndo();
            pendingScroll = scrollY;
            render();
        }
    }

    private void undoDelete() {
        if (undo.isEmpty()) return;
        if (changedOnDisk()) {
            Ui.confirm(this, "Note changed elsewhere",
                    "This note was changed on another device since you deleted that text. "
                            + "Undo anyway and replace those changes?",
                    "Undo", this::restoreUndo);
        } else {
            restoreUndo();
        }
    }

    private void restoreUndo() {
        String[] last = undo.peek();
        if (last == null) return;
        if (writeNote(last[0].replace("\r\n", "\n"), () -> { })) {
            undo.pop();
            showUndo();
            pendingScroll = Integer.parseInt(last[1]);
            render();
        }
    }

    private void clearUndo() {
        undo.clear();
        showUndo();
    }

    private void showUndo() {
        if (undoBtn != null) undoBtn.setVisibility(undo.isEmpty() ? View.GONE : View.VISIBLE);
    }

    @Override
    public void onBackPressed() {
        if (editing) cancelEdit();
        else super.onBackPressed();
    }

    @Override
    protected void onResume() {
        super.onResume();
        // Pick up a newer copy that arrived over USB while this note was open.
        if (file != null && !editing && changedOnDisk()) load(file);
    }

    @Override
    protected void onPause() {
        super.onPause();
        // Keep edits safe if the app is closed while editing, unless the file
        // was changed elsewhere (then the user decides when they come back).
        if (editing && dirty() && !changedOnDisk()) writeNote(editor.getText().toString(), () -> { });
    }
}
