#include <gtk/gtk.h>
#include <gio/gio.h>
#include <stdio.h>
#include <string.h>

/* External libphosh symbols (resolved at runtime by Phosh) */
extern GType phosh_quick_setting_get_type (void);
extern void  phosh_quick_setting_set_active (gpointer self, gboolean active);
extern GType phosh_status_icon_get_type (void);
extern GtkWidget *phosh_status_icon_new (void);
extern void  phosh_status_icon_set_icon_name (gpointer self, const char *icon_name);
extern void  phosh_status_icon_set_info (gpointer self, const char *info);
extern void  phosh_status_icon_set_pixel_size (gpointer self, guint size);

#define BUS_NAME   "org.masala.Chai.StayAwake"
#define OBJ_PATH   "/org/masala/Chai/StayAwake"
#define IFACE_NAME "org.masala.Chai.StayAwake"

typedef struct {
  GtkWidget       *qs;          /* weak-owned by widget lifecycle */
  GtkWidget       *status_icon; /* child PhoshStatusIcon */
  GSettings       *session_settings;
  GDBusConnection *bus;
  guint            sig_id;
  guint            watch_id;
  gboolean         daemon_present;
  gchar           *mode;
  gint             target_sec;
  gint             added_sec;
} AwakeQsPriv;

static GQuark priv_quark = 0;

static void
format_short (gint sec, char *buf, size_t len)
{
  if (sec <= 0) {
    g_strlcpy (buf, "Never", len);
  } else if (sec < 60) {
    g_snprintf (buf, len, "%ds", sec);
  } else {
    gint m = sec / 60;
    gint r = sec % 60;
    if (r == 0) {
      if (m >= 60 && m % 60 == 0)
        g_snprintf (buf, len, "%dh", m / 60);
      else
        g_snprintf (buf, len, "%dm", m);
    } else {
      g_snprintf (buf, len, "%dm%ds", m, r);
    }
  }
}

static guint
read_default_sec (AwakeQsPriv *p)
{
  if (p->session_settings)
    return g_settings_get_uint (p->session_settings, "idle-delay");
  return 60;
}

static void
update_ui (AwakeQsPriv *p)
{
  char buf[64];

  if (g_strcmp0 (p->mode, "insomnia") == 0) {
    phosh_quick_setting_set_active (p->qs, TRUE);
    phosh_status_icon_set_icon_name (p->status_icon, "weather-clear-night-symbolic");
    phosh_status_icon_set_info (p->status_icon, "Insomnia");
  } else if (g_strcmp0 (p->mode, "extended") == 0) {
    char tot[24], add[24];
    format_short (p->target_sec, tot, sizeof (tot));
    format_short (p->added_sec, add, sizeof (add));
    g_snprintf (buf, sizeof (buf), "%s (+%s)", tot, add);
    phosh_quick_setting_set_active (p->qs, TRUE);
    phosh_status_icon_set_icon_name (p->status_icon, "preferences-system-time-symbolic");
    phosh_status_icon_set_info (p->status_icon, buf);
  } else {
    guint def = read_default_sec (p);
    format_short ((gint) def, buf, sizeof (buf));
    phosh_quick_setting_set_active (p->qs, FALSE);
    phosh_status_icon_set_icon_name (p->status_icon, "preferences-system-time-symbolic");
    phosh_status_icon_set_info (p->status_icon, buf);
  }
}

static void
apply_state (AwakeQsPriv *p, const char *mode, gint target_sec, gint added_sec)
{
  g_free (p->mode);
  p->mode = g_strdup (mode ? mode : "idle");
  p->target_sec = target_sec;
  p->added_sec = added_sec;
  update_ui (p);
}

static void
on_state_changed (GDBusConnection *conn,
                  const gchar     *sender,
                  const gchar     *path,
                  const gchar     *iface,
                  const gchar     *signal,
                  GVariant        *params,
                  gpointer         user_data)
{
  AwakeQsPriv *p = user_data;
  const gchar *mode = NULL;
  gint rem = 0, target = 0, added = 0, def = 0;

  g_variant_get (params, "(&siiii)", &mode, &rem, &target, &added, &def);
  apply_state (p, mode, target, added);
}

static void
on_get_state_done (GObject *source, GAsyncResult *res, gpointer user_data)
{
  GWeakRef *wr = user_data;
  GtkWidget *qs = g_weak_ref_get (wr);
  g_weak_ref_clear (wr);
  g_free (wr);

  GVariant *v = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), res, NULL);
  if (!v) {
    if (qs)
      g_object_unref (qs);
    return;
  }
  if (qs) {
    AwakeQsPriv *p = g_object_get_qdata (G_OBJECT (qs), priv_quark);
    if (p) {
      const gchar *mode = NULL;
      gint rem = 0, target = 0, added = 0, def = 0;
      g_variant_get (v, "(&siiii)", &mode, &rem, &target, &added, &def);
      apply_state (p, mode, target, added);
    }
    g_object_unref (qs);
  }
  g_variant_unref (v);
}

static void
fetch_state (AwakeQsPriv *p)
{
  if (!p->bus)
    return;
  GWeakRef *wr = g_new0 (GWeakRef, 1);
  g_weak_ref_init (wr, p->qs);
  g_dbus_connection_call (p->bus,
                          BUS_NAME,
                          OBJ_PATH,
                          IFACE_NAME,
                          "GetState",
                          NULL,
                          G_VARIANT_TYPE ("(siiii)"),
                          G_DBUS_CALL_FLAGS_NO_AUTO_START,
                          1000,
                          NULL,
                          on_get_state_done,
                          wr);
}

static void
on_name_appeared (GDBusConnection *conn, const gchar *name, const gchar *owner, gpointer user_data)
{
  AwakeQsPriv *p = user_data;
  p->daemon_present = TRUE;
  fetch_state (p);
}

static void
on_name_vanished (GDBusConnection *conn, const gchar *name, gpointer user_data)
{
  AwakeQsPriv *p = user_data;
  p->daemon_present = FALSE;
  apply_state (p, "idle", 0, 0);
}

static void
on_bus_ready (GObject *source, GAsyncResult *res, gpointer user_data)
{
  GWeakRef *wr = user_data;
  GtkWidget *qs = g_weak_ref_get (wr);
  g_weak_ref_clear (wr);
  g_free (wr);

  GDBusConnection *bus = g_bus_get_finish (res, NULL);
  if (!bus) {
    if (qs)
      g_object_unref (qs);
    return;
  }
  if (!qs) {
    g_object_unref (bus);
    return;
  }
  AwakeQsPriv *p = g_object_get_qdata (G_OBJECT (qs), priv_quark);
  if (p) {
    p->bus = bus;
    p->sig_id = g_dbus_connection_signal_subscribe (p->bus,
                                                    BUS_NAME,
                                                    IFACE_NAME,
                                                    "StateChanged",
                                                    OBJ_PATH,
                                                    NULL,
                                                    G_DBUS_SIGNAL_FLAGS_NONE,
                                                    on_state_changed,
                                                    p,
                                                    NULL);
    p->watch_id = g_bus_watch_name_on_connection (p->bus,
                                                  BUS_NAME,
                                                  G_BUS_NAME_WATCHER_FLAGS_NONE,
                                                  on_name_appeared,
                                                  on_name_vanished,
                                                  p,
                                                  NULL);
  } else {
    g_object_unref (bus);
  }
  g_object_unref (qs);
}

static void
spawn_tap (void)
{
  gchar *local_bin = g_build_filename (g_get_home_dir (), ".local", "bin", "masala-chai", NULL);
  const gchar *exe = g_file_test (local_bin, G_FILE_TEST_IS_EXECUTABLE) ? local_bin : "masala-chai";
  gchar *argv[] = { (gchar *) exe, "awake", "tap", NULL };
  g_spawn_async (NULL, argv, NULL, G_SPAWN_SEARCH_PATH, NULL, NULL, NULL, NULL);
  g_free (local_bin);
}

static void
on_tap_call_done (GObject *source, GAsyncResult *res, gpointer user_data)
{
  GError *err = NULL;
  GVariant *v = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), res, &err);
  if (v) {
    g_variant_unref (v);
  } else {
    if (err)
      g_error_free (err);
    spawn_tap ();
  }
}

static void
on_clicked (GtkWidget *qs, gpointer user_data)
{
  AwakeQsPriv *p = g_object_get_qdata (G_OBJECT (qs), priv_quark);
  if (p && p->bus && p->daemon_present) {
    g_dbus_connection_call (p->bus,
                            BUS_NAME,
                            OBJ_PATH,
                            IFACE_NAME,
                            "Tap",
                            NULL,
                            NULL,
                            G_DBUS_CALL_FLAGS_NO_AUTO_START,
                            1000,
                            NULL,
                            on_tap_call_done,
                            NULL);
  } else {
    spawn_tap ();
  }
}

static void
on_idle_delay_changed (GSettings *settings, const gchar *key, gpointer user_data)
{
  AwakeQsPriv *p = user_data;
  if (g_strcmp0 (p->mode, "idle") == 0)
    update_ui (p);
}

static void
priv_free (gpointer data)
{
  AwakeQsPriv *p = data;
  if (p->watch_id)
    g_bus_unwatch_name (p->watch_id);
  if (p->bus && p->sig_id)
    g_dbus_connection_signal_unsubscribe (p->bus, p->sig_id);
  g_clear_object (&p->bus);
  if (p->session_settings) {
    g_signal_handlers_disconnect_by_data (p->session_settings, p);
    g_clear_object (&p->session_settings);
  }
  g_free (p->mode);
  g_free (p);
}

static void
awake_qs_init (GTypeInstance *instance, gpointer g_class)
{
  GtkWidget *self = GTK_WIDGET (instance);
  AwakeQsPriv *p = g_new0 (AwakeQsPriv, 1);
  p->qs = self;
  p->mode = g_strdup ("idle");

  p->status_icon = phosh_status_icon_new ();
  phosh_status_icon_set_pixel_size (p->status_icon, 16);
  gtk_widget_show (p->status_icon);

  g_object_set (self, "status-icon", p->status_icon, NULL);
  g_object_set_qdata_full (G_OBJECT (self), priv_quark, p, priv_free);

  p->session_settings = g_settings_new ("org.gnome.desktop.session");
  g_signal_connect (p->session_settings, "changed::idle-delay",
                    G_CALLBACK (on_idle_delay_changed), p);

  g_signal_connect (self, "clicked", G_CALLBACK (on_clicked), NULL);
  update_ui (p);

  GWeakRef *wr = g_new0 (GWeakRef, 1);
  g_weak_ref_init (wr, self);
  g_bus_get (G_BUS_TYPE_SESSION, NULL, on_bus_ready, wr);
}

static GType
masala_chai_awake_qs_get_type (void)
{
  static GType type_id = 0;
  if (g_once_init_enter (&type_id)) {
    priv_quark = g_quark_from_static_string ("masala-chai-awake-qs-priv");
    GType parent = phosh_quick_setting_get_type ();
    GTypeQuery q;
    g_type_query (parent, &q);
    GType t = g_type_register_static_simple (parent,
                                             "MasalaChaiAwakeQuickSetting",
                                             q.class_size,
                                             NULL,
                                             q.instance_size,
                                             awake_qs_init,
                                             0);
    g_once_init_leave (&type_id, t);
  }
  return type_id;
}

G_MODULE_EXPORT void
g_io_module_load (GIOModule *module)
{
  g_type_module_use (G_TYPE_MODULE (module));
  g_io_extension_point_implement ("phosh-quick-setting-widget",
                                  masala_chai_awake_qs_get_type (),
                                  "masala-chai-awake-quick-setting",
                                  10);
}

G_MODULE_EXPORT void
g_io_module_unload (GIOModule *module)
{
}

G_MODULE_EXPORT char **
g_io_phosh_plugin_masala_chai_awake_quick_setting_query (void)
{
  char *eps[] = { "phosh-quick-setting-widget", NULL };
  return g_strdupv (eps);
}
