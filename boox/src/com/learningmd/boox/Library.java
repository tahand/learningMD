package com.learningmd.boox;

import android.content.Context;
import android.media.MediaScannerConnection;
import android.os.Environment;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.Charset;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;

/** The library folder on shared storage, and file helpers. */
final class Library {

    static final String FOLDER = "LearningMD Library";
    static final String ASSETS = "_assets";
    private static final Charset UTF8 = Charset.forName("UTF-8");
    private static final String INVALID = "\\/:*?\"<>|";

    private Library() {}

    /** Documents/LearningMD Library on the device's internal shared storage. */
    static File root() {
        File docs = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOCUMENTS);
        return new File(docs, FOLDER);
    }

    static boolean isMd(File f) {
        String n = f.getName().toLowerCase(Locale.ROOT);
        return (n.endsWith(".md") || n.endsWith(".markdown")) && !f.isDirectory();
    }

    static String displayName(File f) {
        String n = f.getName();
        if (!f.isDirectory()) {
            int dot = n.lastIndexOf('.');
            if (dot > 0) n = n.substring(0, dot);
        }
        return n;
    }

    private static boolean visible(File f) {
        String n = f.getName();
        if (n.startsWith(".") || n.equals(ASSETS)) return false;
        return f.isDirectory() || isMd(f);
    }

    /** Folders and Markdown files in a folder, in natural order (2 before 10). */
    static List<File> list(File dir) {
        List<File> out = new ArrayList<>();
        File[] fs = dir.listFiles();
        if (fs == null) return out;
        for (File f : fs) if (visible(f)) out.add(f);
        Collections.sort(out, NATURAL);
        return out;
    }

    /** Every Markdown file under a folder, in reading order. */
    static List<File> allNotes(File dir) {
        List<File> out = new ArrayList<>();
        collect(dir, out, 0);
        return out;
    }

    private static void collect(File dir, List<File> out, int depth) {
        if (depth > 32) return;
        for (File f : list(dir)) {
            if (f.isDirectory()) collect(f, out, depth + 1);
            else out.add(f);
        }
    }

    static final Comparator<File> NATURAL = new Comparator<File>() {
        @Override public int compare(File a, File b) {
            int c = compareNatural(a.getName(), b.getName());
            return c != 0 ? c : a.getName().compareTo(b.getName());
        }
    };

    static int compareNatural(String a, String b) {
        int i = 0, j = 0;
        while (i < a.length() && j < b.length()) {
            char ca = a.charAt(i), cb = b.charAt(j);
            if (Character.isDigit(ca) && Character.isDigit(cb)) {
                int si = i, sj = j;
                while (i < a.length() && Character.isDigit(a.charAt(i))) i++;
                while (j < b.length() && Character.isDigit(b.charAt(j))) j++;
                String na = stripZeros(a.substring(si, i)), nb = stripZeros(b.substring(sj, j));
                if (na.length() != nb.length()) return na.length() - nb.length();
                int c = na.compareTo(nb);
                if (c != 0) return c;
            } else {
                int c = Character.toLowerCase(ca) - Character.toLowerCase(cb);
                if (c != 0) return c;
                i++;
                j++;
            }
        }
        return (a.length() - i) - (b.length() - j);
    }

    private static String stripZeros(String s) {
        int k = 0;
        while (k < s.length() - 1 && s.charAt(k) == '0') k++;
        return s.substring(k);
    }

    /** A name that is also valid on Windows, or null. */
    static String validName(String name) {
        if (name == null) return null;
        String n = name.trim();
        while (n.endsWith(".")) n = n.substring(0, n.length() - 1).trim();
        if (n.isEmpty() || n.equals("..")) return null;
        for (int k = 0; k < n.length(); k++) {
            char c = n.charAt(k);
            if (c < 32 || INVALID.indexOf(c) >= 0) return null;
        }
        return n;
    }

    static boolean isInside(File f, File dir) {
        try {
            String fp = f.getCanonicalPath(), dp = dir.getCanonicalPath();
            return fp.equals(dp) || fp.startsWith(dp + File.separator);
        } catch (IOException e) {
            return false;
        }
    }

    static String read(File f) throws IOException {
        InputStream in = new FileInputStream(f);
        try {
            ByteArrayOutputStream buf = new ByteArrayOutputStream();
            byte[] b = new byte[16384];
            int r;
            while ((r = in.read(b)) > 0) buf.write(b, 0, r);
            return new String(buf.toByteArray(), UTF8);
        } finally {
            in.close();
        }
    }

    /** Writes via a temporary file so a failed write never leaves half a note. */
    static void write(File f, String text) throws IOException {
        File tmp = new File(f.getParentFile(), "." + f.getName() + ".tmp");
        OutputStream out = new FileOutputStream(tmp);
        try {
            out.write(text.getBytes(UTF8));
            out.flush();
            ((FileOutputStream) out).getFD().sync();
        } finally {
            out.close();
        }
        if (!tmp.renameTo(f)) {
            // Fall back to writing in place.
            tmp.delete();
            OutputStream direct = new FileOutputStream(f);
            try {
                direct.write(text.getBytes(UTF8));
            } finally {
                direct.close();
            }
        }
    }

    /** All paths in a tree, the root included. */
    static List<String> tree(File f) {
        List<String> out = new ArrayList<>();
        addTree(f, out, 0);
        return out;
    }

    private static void addTree(File f, List<String> out, int depth) {
        out.add(f.getAbsolutePath());
        if (depth > 32 || !f.isDirectory()) return;
        File[] fs = f.listFiles();
        if (fs != null) for (File c : fs) addTree(c, out, depth + 1);
    }

    static boolean deleteTree(File f) {
        if (f.isDirectory()) {
            File[] fs = f.listFiles();
            if (fs != null) for (File c : fs) deleteTree(c);
        }
        return f.delete();
    }

    /**
     * Tells Android's media index about changed paths. The USB (MTP) view the
     * PC sees comes from that index, so without this, new or renamed notes
     * would not show up on the PC until the Boox is restarted.
     */
    static void scan(Context c, List<String> paths) {
        if (paths.isEmpty()) return;
        MediaScannerConnection.scanFile(c.getApplicationContext(),
                paths.toArray(new String[0]), null, null);
    }

    static void scan(Context c, String... paths) {
        List<String> l = new ArrayList<>();
        Collections.addAll(l, paths);
        scan(c, l);
    }
}
