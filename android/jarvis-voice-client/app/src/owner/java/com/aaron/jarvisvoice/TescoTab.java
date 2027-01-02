package com.aaron.jarvisvoice;

import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;

/** Display the existing private screen in a browser-owned tab. No form or JS bridge. */
final class TescoTab {
    private TescoTab() {}

    static Intent create(Context context, Uri screen) {
        for (String pkg : new String[]{"com.android.chrome", "com.sec.android.app.sbrowser"}) {
            Intent service = new Intent("android.support.customtabs.action.CustomTabsService").setPackage(pkg);
            if (context.getPackageManager().resolveService(service, 0) != null) {
                return intent(screen, pkg);
            }
        }
        return null;
    }

    static Intent intent(Uri screen, String pkg) {
        if (!"com.android.chrome".equals(pkg) && !"com.sec.android.app.sbrowser".equals(pkg)) return null;
        if (screen == null || !screen.toString().matches(
                "https://[a-z0-9-]+[.][a-z0-9.-]+[.]ts[.]net:18931/vnc[.]html#autoconnect=true&resize=scale&path=screen/[a-f0-9]{48}"))
            return null;
        Bundle options = new Bundle();
        options.putBinder("android.support.customtabs.extra.SESSION", null);
        options.putInt("androidx.browser.customtabs.extra.SHARE_STATE", 2);
        return new Intent(Intent.ACTION_VIEW, screen).setPackage(pkg)
                .addCategory(Intent.CATEGORY_BROWSABLE)
                .addFlags(Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS | Intent.FLAG_ACTIVITY_NO_HISTORY)
                .putExtras(options);
    }
}
