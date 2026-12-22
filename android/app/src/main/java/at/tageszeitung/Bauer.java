package at.tageszeitung;

import android.content.Context;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.io.File;

/** Baut eine Ausgabe – egal ob aus der App oder im Hintergrund. Es läuft immer nur ein Bau gleichzeitig. */
public class Bauer {
    private static boolean laeuft = false;

    public static synchronized boolean starten() {
        if (laeuft) return false;
        laeuft = true;
        return true;
    }

    public static File datei(Context c) { return new File(c.getFilesDir(), "zeitung.html"); }

    /** Nur nach starten() aufrufen. Liefert "OK" oder den Fehlertext. */
    public static String bauen(Context c) {
        try {
            File neu = new File(c.getFilesDir(), "zeitung.neu.html");
            String r;
            try {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(c.getApplicationContext()));
                r = Python.getInstance().getModule("app_start").callAttr("bauen", neu.getAbsolutePath(), c.getFilesDir().getAbsolutePath()).toString();
            } catch (Throwable e) {
                r = "FEHLER\n" + e;
            }
            boolean ok = r.startsWith("OK") && neu.exists() && neu.length() > 1000 && neu.renameTo(datei(c));
            return ok ? "OK" : r;
        } finally {
            synchronized (Bauer.class) { laeuft = false; }
        }
    }
}
