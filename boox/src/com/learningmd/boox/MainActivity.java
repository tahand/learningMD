package com.learningmd.boox;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** Library browser: folders and notes in Documents/LearningMD Library. */
public class MainActivity extends Activity {

    private static final int REQ_STORAGE = 1;
    private static final String BAD_NAME = "Names can't be empty or contain \\ / : * ? \" < > |";

    private File root;
    private File current;
    private TextView titleView;
    private TextView emptyView;
    private LinearLayout permBox;
    private FrameLayout body;
    private Button upBtn;
    private final ArrayList<File> items = new ArrayList<>();
    private ArrayAdapter<File> adapter;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        root = Library.root();

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(Color.WHITE);

        LinearLayout bar = Ui.bar(this);
        upBtn = Ui.button(this, "‹ Up", v -> goUp());
        titleView = Ui.title(this);
        bar.addView(upBtn);
        bar.addView(titleView);
        bar.addView(Ui.button(this, "+ Note", v -> newNote()));
        bar.addView(Ui.button(this, "+ Folder", v -> newFolder()));
        bar.addView(Ui.button(this, "Refresh", v -> refresh()));
        page.addView(bar);
        page.addView(Ui.rule(this));

        // Shown until storage access is granted.
        permBox = new LinearLayout(this);
        permBox.setOrientation(LinearLayout.VERTICAL);
        permBox.setGravity(Gravity.CENTER_HORIZONTAL);
        int p = Ui.dp(this, 28);
        permBox.setPadding(p, p, p, p);
        TextView msg = new TextView(this);
        msg.setTextSize(18);
        msg.setTextColor(Color.BLACK);
        msg.setText("LearningMD keeps your notes in\n\nDocuments › " + Library.FOLDER
                + "\n\non this device's storage, so you can copy them to and from your PC over USB."
                + "\n\nAllow access to storage to continue.");
        msg.setGravity(Gravity.CENTER_HORIZONTAL);
        permBox.addView(msg);
        Button grant = Ui.button(this, "Allow storage access", v -> requestAccess());
        ((LinearLayout.LayoutParams) grant.getLayoutParams()).topMargin = Ui.dp(this, 24);
        permBox.addView(grant);
        page.addView(permBox);

        body = new FrameLayout(this);
        ListView list = new ListView(this);
        list.setDivider(new ColorDrawable(0xFF999999));
        list.setDividerHeight(1);
        list.setSelector(new ColorDrawable(0xFFDDDDDD));
        list.setOverScrollMode(View.OVER_SCROLL_NEVER);
        emptyView = new TextView(this);
        emptyView.setTextSize(18);
        emptyView.setTextColor(Color.BLACK);
        emptyView.setPadding(p, p, p, p);
        body.addView(list);
        body.addView(emptyView);
        list.setEmptyView(emptyView);
        page.addView(body, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        adapter = new ArrayAdapter<File>(this, 0, items) {
            @Override
            public View getView(int pos, View convert, ViewGroup parent) {
                TextView t = convert instanceof TextView ? (TextView) convert : row();
                File f = getItem(pos);
                boolean dir = f.isDirectory();
                t.setText((dir ? "📁  " : "📄  ") + Library.displayName(f));
                t.setTypeface(dir ? Typeface.DEFAULT_BOLD : Typeface.DEFAULT);
                return t;
            }
        };
        list.setAdapter(adapter);
        list.setOnItemClickListener((parent, v, pos, id) -> open(items.get(pos)));
        list.setOnItemLongClickListener((parent, v, pos, id) -> {
            itemMenu(items.get(pos));
            return true;
        });
        setContentView(page);

        current = root;
        String saved = prefs().getString("folder", null);
        if (saved != null) {
            File f = new File(saved);
            if (f.isDirectory() && Library.isInside(f, root)) current = f;
        }
    }

    private TextView row() {
        TextView t = new TextView(this);
        t.setTextSize(19);
        t.setTextColor(Color.BLACK);
        int h = Ui.dp(this, 16);
        t.setPadding(Ui.dp(this, 18), h, Ui.dp(this, 18), h);
        return t;
    }

    private SharedPreferences prefs() {
        return getSharedPreferences("learningmd", MODE_PRIVATE);
    }

    @Override
    protected void onResume() {
        super.onResume();
        refresh();
    }

    private void refresh() {
        boolean ok = hasAccess();
        permBox.setVisibility(ok ? View.GONE : View.VISIBLE);
        body.setVisibility(ok ? View.VISIBLE : View.GONE);
        if (!ok) {
            titleView.setText("LearningMD");
            Ui.enable(upBtn, false);
            return;
        }
        if (!root.exists() && root.mkdirs()) Library.scan(this, root.getAbsolutePath());
        if (!current.isDirectory()) current = root;
        items.clear();
        items.addAll(Library.list(current));
        adapter.notifyDataSetChanged();
        boolean atRoot = current.equals(root);
        titleView.setText(atRoot ? Library.FOLDER : relative(current));
        Ui.enable(upBtn, !atRoot);
        emptyView.setText(atRoot
                ? "Your library is empty.\n\nConnect this device to your PC with a USB cable, open it in "
                + "File Explorer and copy .md files or whole folders into:\n\n"
                + "Internal shared storage › Documents › " + Library.FOLDER
                + "\n\nThen tap Refresh. Tap + Note to write a new note here."
                : "This folder is empty.");
        prefs().edit().putString("folder", current.getAbsolutePath()).apply();
    }

    private String relative(File f) {
        String r = root.getAbsolutePath(), p = f.getAbsolutePath();
        return p.startsWith(r + "/") ? p.substring(r.length() + 1).replace("/", " › ") : f.getName();
    }

    // ---------------------------------------------------------------- access

    private boolean hasAccess() {
        if (Build.VERSION.SDK_INT >= 30) return Environment.isExternalStorageManager();
        if (Build.VERSION.SDK_INT >= 23) {
            return checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE)
                    == PackageManager.PERMISSION_GRANTED;
        }
        return true;
    }

    private void requestAccess() {
        if (Build.VERSION.SDK_INT >= 30) {
            try {
                startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                        Uri.parse("package:" + getPackageName())));
            } catch (Exception e) {
                startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
            }
        } else if (Build.VERSION.SDK_INT >= 23) {
            requestPermissions(new String[]{
                    Manifest.permission.READ_EXTERNAL_STORAGE,
                    Manifest.permission.WRITE_EXTERNAL_STORAGE}, REQ_STORAGE);
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        refresh();
    }

    // ---------------------------------------------------------------- navigation

    private void open(File f) {
        if (f.isDirectory()) {
            current = f;
            refresh();
        } else {
            openNote(f, false);
        }
    }

    private void openNote(File f, boolean edit) {
        Intent i = new Intent(this, ViewerActivity.class);
        i.putExtra(ViewerActivity.EXTRA_PATH, f.getAbsolutePath());
        i.putExtra(ViewerActivity.EXTRA_EDIT, edit);
        startActivity(i);
    }

    private void goUp() {
        if (!current.equals(root) && current.getParentFile() != null) {
            current = current.getParentFile();
            refresh();
        }
    }

    @Override
    public void onBackPressed() {
        if (hasAccess() && !current.equals(root)) goUp();
        else super.onBackPressed();
    }

    // ---------------------------------------------------------------- file actions

    private void newNote() {
        if (!hasAccess()) return;
        Ui.ask(this, "New note", "", name -> {
            String n = Library.validName(name);
            if (n == null) { Ui.toast(this, BAD_NAME); return; }
            String title = n;
            if (!n.toLowerCase(Locale.ROOT).endsWith(".md")) n += ".md";
            else title = n.substring(0, n.length() - 3);
            File f = new File(current, n);
            if (f.exists()) { Ui.toast(this, "\"" + n + "\" already exists."); return; }
            try {
                Library.write(f, "# " + title + "\n\n");
            } catch (IOException e) {
                Ui.toast(this, "Couldn't create the note: " + e.getMessage());
                return;
            }
            Library.scan(this, f.getAbsolutePath());
            openNote(f, true);
        });
    }

    private void newFolder() {
        if (!hasAccess()) return;
        Ui.ask(this, "New folder", "", name -> {
            String n = Library.validName(name);
            if (n == null) { Ui.toast(this, BAD_NAME); return; }
            File f = new File(current, n);
            if (f.exists()) { Ui.toast(this, "\"" + n + "\" already exists."); return; }
            if (!f.mkdirs()) { Ui.toast(this, "Couldn't create the folder."); return; }
            Library.scan(this, f.getAbsolutePath());
            refresh();
        });
    }

    private void itemMenu(final File f) {
        new AlertDialog.Builder(this)
                .setTitle(Library.displayName(f))
                .setItems(new String[]{"Open", "Rename", "Delete"}, (d, which) -> {
                    if (which == 0) open(f);
                    else if (which == 1) rename(f);
                    else delete(f);
                })
                .show();
    }

    private void rename(final File f) {
        final boolean note = !f.isDirectory();
        Ui.ask(this, "Rename", Library.displayName(f), name -> {
            String n = Library.validName(name);
            if (n == null) { Ui.toast(this, BAD_NAME); return; }
            if (note && !n.toLowerCase(Locale.ROOT).endsWith(".md")) {
                String old = f.getName();
                int dot = old.lastIndexOf('.');
                n += dot > 0 ? old.substring(dot) : ".md";
            }
            File target = new File(f.getParentFile(), n);
            if (target.getAbsolutePath().equals(f.getAbsolutePath())) return;
            if (target.exists() && !target.getName().equalsIgnoreCase(f.getName())) {
                Ui.toast(this, "\"" + n + "\" already exists.");
                return;
            }
            List<String> paths = Library.tree(f);
            if (!f.renameTo(target)) { Ui.toast(this, "Couldn't rename."); return; }
            paths.addAll(Library.tree(target));
            Library.scan(this, paths);
            refresh();
        });
    }

    private void delete(final File f) {
        boolean dir = f.isDirectory();
        Ui.confirm(this, "Delete \"" + Library.displayName(f) + "\"?",
                dir ? "The folder and everything in it will be deleted from this device. This can't be undone."
                        : "The note will be deleted from this device. This can't be undone.",
                "Delete", () -> {
                    List<String> paths = Library.tree(f);
                    if (!Library.deleteTree(f)) Ui.toast(this, "Some items couldn't be deleted.");
                    Library.scan(this, paths);
                    refresh();
                });
    }
}
