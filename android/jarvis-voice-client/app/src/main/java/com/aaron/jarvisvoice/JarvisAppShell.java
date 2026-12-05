package com.aaron.jarvisvoice;

import android.app.Activity;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageButton;
import android.widget.LinearLayout;
import android.widget.TextView;

/** One visual header and primary navigation shell shared by Home, Chat and Tasks. */
final class JarvisAppShell {
    enum Destination { HOME, CHAT, TASKS, SETTINGS }

    interface Actions {
        void onMode();
        void onNotifications();
        void onNewChat();
        void onClearChat();
        void onSettings();
        default void onHome() {}
        void onChat();
        void onTasks();
    }

    static final class Header {
        final LinearLayout view;
        final LinearLayout topBar;
        final LinearLayout navigationFrame;
        final TextView mode;
        final TextView context;
        final TextView homeTab;
        final TextView chatTab;
        final TextView tasksTab;
        final ImageButton notifications;
        final ImageButton newChat;
        final ImageButton clearChat;
        final ImageButton settings;

        Header(
            LinearLayout view,
            LinearLayout topBar,
            LinearLayout navigationFrame,
            TextView mode,
            TextView context,
            TextView homeTab,
            TextView chatTab,
            TextView tasksTab,
            ImageButton notifications,
            ImageButton newChat,
            ImageButton clearChat,
            ImageButton settings
        ) {
            this.view = view;
            this.topBar = topBar;
            this.navigationFrame = navigationFrame;
            this.mode = mode;
            this.context = context;
            this.homeTab = homeTab;
            this.chatTab = chatTab;
            this.tasksTab = tasksTab;
            this.notifications = notifications;
            this.newChat = newChat;
            this.clearChat = clearChat;
            this.settings = settings;
        }

        void applySystemInsets(Insets bars) {
            topBar.setPadding(
                JarvisUi.dp(topBar.getContext(), JarvisUi.PAGE_MARGIN) + bars.left,
                JarvisUi.dp(topBar.getContext(), JarvisUi.HEADER_TOP) + bars.top,
                JarvisUi.dp(topBar.getContext(), JarvisUi.PAGE_MARGIN) + bars.right,
                JarvisUi.dp(topBar.getContext(), JarvisUi.HEADER_BOTTOM)
            );
            navigationFrame.setPadding(
                JarvisUi.dp(navigationFrame.getContext(), JarvisUi.PAGE_MARGIN) + bars.left,
                0,
                JarvisUi.dp(navigationFrame.getContext(), JarvisUi.PAGE_MARGIN) + bars.right,
                bars.bottom
            );
        }
    }

    private JarvisAppShell() {}

    static Header create(
        Activity activity,
        Destination destination,
        String modeLabel,
        String contextLabel,
        Actions actions
    ) {
        LinearLayout shell = new LinearLayout(activity);
        shell.setOrientation(LinearLayout.VERTICAL);
        shell.setBackgroundColor(JarvisUi.WHITE);
        shell.setContentDescription("Jarvis app header");

        LinearLayout topBar = new LinearLayout(activity);
        topBar.setOrientation(LinearLayout.HORIZONTAL);
        topBar.setGravity(Gravity.CENTER_VERTICAL);
        topBar.setBackgroundColor(JarvisUi.WHITE);
        topBar.setPadding(
            JarvisUi.dp(activity, JarvisUi.PAGE_MARGIN),
            JarvisUi.dp(activity, JarvisUi.HEADER_TOP),
            JarvisUi.dp(activity, JarvisUi.PAGE_MARGIN),
            JarvisUi.dp(activity, JarvisUi.HEADER_BOTTOM)
        );

        LinearLayout titleBlock = new LinearLayout(activity);
        titleBlock.setOrientation(LinearLayout.VERTICAL);
        TextView title = JarvisUi.text(activity, "J A R V I S", 18, JarvisUi.BLACK);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        title.setLetterSpacing(0.12f);
        titleBlock.addView(title, matchWrap());
        TextView mode = JarvisUi.text(activity, modeLabel, 13, JarvisUi.BLACK);
        mode.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        mode.setPadding(0, JarvisUi.dp(activity, 3), JarvisUi.dp(activity, 12), JarvisUi.dp(activity, 2));
        mode.setContentDescription("Assistant selector, " + modeLabel.replace("⌄", "").trim());
        mode.setOnClickListener(view -> actions.onMode());
        mode.setMinHeight(JarvisUi.dp(activity, JarvisUi.TOUCH_TARGET));
        mode.setGravity(Gravity.CENTER_VERTICAL);
        titleBlock.addView(mode, matchWrap());
        TextView context = JarvisUi.text(activity, contextLabel, 12, JarvisUi.MID);
        context.setMaxLines(2);
        context.setPadding(0, JarvisUi.dp(activity, 2), JarvisUi.dp(activity, 8), 0);
        titleBlock.addView(context, matchWrap());
        topBar.addView(titleBlock, new LinearLayout.LayoutParams(
            0,
            ViewGroup.LayoutParams.WRAP_CONTENT,
            1f
        ));

        ImageButton notifications = action(
            activity, R.drawable.ic_notifications, "House activity", JarvisUi.BLACK, actions::onNotifications
        );
        topBar.addView(notifications, iconParams(activity, 0));
        ImageButton newChat = action(
            activity, R.drawable.ic_add, "New chat", JarvisUi.BLACK, actions::onNewChat
        );

        ImageButton clearChat = action(
            activity, R.drawable.ic_delete, "Clear current chat", JarvisUi.DANGER, actions::onClearChat
        );

        ImageButton settings = action(
            activity, R.drawable.ic_settings, "Settings", JarvisUi.BLACK, actions::onSettings
        );
        ImageButton menu = action(activity, R.drawable.ic_more, "Conversation menu", JarvisUi.BLACK, () -> {
            java.util.ArrayList<String> labels = new java.util.ArrayList<>();
            java.util.ArrayList<Runnable> callbacks = new java.util.ArrayList<>();
            if (newChat.getVisibility() == View.VISIBLE) {
                boolean developer = mode.getText().toString().contains("Developer");
                labels.add(developer ? (destination == Destination.CHAT ? "Delete developer session" : "Open developer session") : "New chat");
                callbacks.add(actions::onNewChat);
            }
            if (clearChat.getVisibility() == View.VISIBLE) {
                labels.add("Clear current chat"); callbacks.add(actions::onClearChat);
            }
            labels.add("Advanced tools and assistant mode"); callbacks.add(actions::onMode);
            new android.app.AlertDialog.Builder(activity).setTitle("Conversation")
                .setItems(labels.toArray(new String[0]), (dialog, which) -> callbacks.get(which).run())
                .setNegativeButton("Close", null).show();
        });
        topBar.addView(menu, iconParams(activity, 0));
        shell.addView(topBar, matchWrap());

        LinearLayout navigationFrame = navigation(activity, destination,
            actions::onHome, actions::onChat, actions::onTasks, actions::onSettings);
        TextView home = navigationFrame.findViewWithTag(Destination.HOME);
        TextView chat = navigationFrame.findViewWithTag(Destination.CHAT);
        TextView tasks = navigationFrame.findViewWithTag(Destination.TASKS);

        return new Header(
            shell,
            topBar,
            navigationFrame,
            mode,
            context,
            home,
            chat,
            tasks,
            notifications,
            newChat,
            clearChat,
            settings
        );
    }

    /** Attach once, after the weighted page body. Height grows with the user's font size. */
    static LinearLayout navigation(Activity activity, Destination selected,
            Runnable home, Runnable chat, Runnable tasks, Runnable settings) {
        LinearLayout frame = new LinearLayout(activity);
        frame.setOrientation(LinearLayout.VERTICAL);
        frame.setContentDescription("Primary navigation");
        frame.setBackgroundColor(JarvisUi.WHITE);
        frame.setPadding(JarvisUi.dp(activity, JarvisUi.PAGE_MARGIN), 0,
            JarvisUi.dp(activity, JarvisUi.PAGE_MARGIN), 0);
        boolean largeType = activity.getResources().getConfiguration().fontScale >= 1.5f;
        LinearLayout row = null;
        String[] labels = {"Home", "Chat", "Tasks", "Settings"};
        int[] icons = {R.drawable.ic_home, R.drawable.ic_chat, R.drawable.ic_tasks, R.drawable.ic_settings};
        Runnable[] actions = {home, chat, tasks, settings};
        for (int i = 0; i < labels.length; i++) {
            if (i == 0 || (largeType && i == 2)) {
                row = new LinearLayout(activity);
                row.setOrientation(LinearLayout.HORIZONTAL);
                frame.addView(row, matchWrap());
            }
            boolean active = selected.ordinal() == i;
            TextView tab = JarvisUi.text(activity, labels[i], 12, active ? JarvisUi.ACCENT : JarvisUi.MID);
            tab.setGravity(Gravity.CENTER);
            tab.setMinHeight(JarvisUi.dp(activity, JarvisUi.PRIMARY_NAV_HEIGHT));
            tab.setPadding(0, JarvisUi.dp(activity, 8), 0, JarvisUi.dp(activity, 8));
            tab.setTypeface(Typeface.create(active ? "sans-serif-medium" : "sans-serif", Typeface.NORMAL));
            android.graphics.drawable.Drawable icon = activity.getDrawable(icons[i]).mutate();
            icon.setTint(active ? JarvisUi.ACCENT : JarvisUi.MID);
            icon.setBounds(0, 0, JarvisUi.dp(activity, 24), JarvisUi.dp(activity, 24));
            if (largeType) tab.setCompoundDrawables(icon, null, null, null);
            else tab.setCompoundDrawables(null, icon, null, null);
            tab.setCompoundDrawablePadding(JarvisUi.dp(activity, 4));
            tab.setBackground(JarvisUi.rounded(activity, active ? JarvisUi.SOFT : JarvisUi.WHITE,
                JarvisUi.RADIUS_SMALL, 0, JarvisUi.LINE));
            tab.setContentDescription(labels[i] + (active ? ", selected" : ""));
            tab.setSelected(active);
            tab.setTag(Destination.values()[i]);
            tab.setFocusable(true);
            Runnable action = actions[i];
            tab.setOnClickListener(view -> action.run());
            row.addView(tab, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1f));
        }
        return frame;
    }

    private static ImageButton action(
        Activity activity,
        int icon,
        String description,
        int foreground,
        Runnable action
    ) {
        ImageButton button = JarvisUi.actionButton(activity, icon, description, foreground);
        button.setOnClickListener(view -> action.run());
        return button;
    }

    private static LinearLayout.LayoutParams iconParams(Activity activity, int marginEnd) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
            JarvisUi.dp(activity, JarvisUi.TOUCH_TARGET),
            JarvisUi.dp(activity, JarvisUi.TOUCH_TARGET)
        );
        params.setMarginEnd(JarvisUi.dp(activity, marginEnd));
        return params;
    }

    private static LinearLayout.LayoutParams matchWrap() {
        return matchWrap(0, 0);
    }

    private static LinearLayout.LayoutParams matchWrap(int top, int bottom) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT
        );
        params.topMargin = top;
        params.bottomMargin = bottom;
        return params;
    }
}
