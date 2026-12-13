#include <gtk/gtk.h>
#include <gio/gio.h>
#include <stdio.h>
#include <string.h>

/* External libphosh symbols (resolved at runtime by Phosh) */
extern GType phosh_status_icon_get_type (void);
extern void  phosh_status_icon_set_icon_name (gpointer self, const char *icon_name);
extern void  phosh_status_icon_set_pixel_size (gpointer self, guint size);
extern void  phosh_status_icon_set_extra_widget (gpointer self, GtkWidget *widget);

#define BUS_NAME   "org.masala.Chai.StayAwake"
#define OBJ_PATH   "/org/masala/Chai/StayAwake"
#define IFACE_NAME "org.masala.Chai.StayAwake"

typedef struct {
  GtkWidget       *si;
  GtkWidget       *label;
  GDBusConnection *bus;
  guint            sig_id;
  guint            watch_id;
} AwakeSiPriv;

static GQuark priv_quark = 0;

static void
format_countdown (gint sec, char *buf, size_t len)
{
  if (sec < 0)
    sec = 0;
  gint h = sec / 3600;
  gint rem = sec % 3600;
  gint m = rem / 60;
  gint s = rem % 60;
  if (h > 0)
    g_snprintf (buf, len, "%d:%02d:%02d", h, m, s);
  else
    g_snprintf (buf, len, "%d:%02d", m, s);
}

static void
apply_state (AwakeSiPriv *p, const char *mode, gint rem_sec)
{
  if (g_strcmp0 (mode, "extended") == 0) {
    char buf[32];
    format_countdown (rem_sec, buf, sizeof (buf));
    phosh_status_icon_set_icon_name (p->si, "preferences-system-time-symbolic");
    gtk_label_set_text (GTK_LABEL (p->label), buf);
    gtk_widget_show (p->label);
    gtk_widget_set_visible (p->si, TRUE);
  } else if (g_strcmp0 (mode, "insomnia") == 0) {
    phosh_status_icon_set_icon_name (p->si, "weather-clear-night-symbolic");
    gtk_label_set_text (GTK_LABEL (p->label), "∞");
    gtk_widget_show (p->label);
    gtk_widget_set_visible (p->si, TRUE);
  } else {
    gtk_widget_set_visible (p->si, FALSE);
  }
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
  AwakeSiPriv *p = user_data;
  const gchar *mode = NULL;
  gint rem = 0, target = 0, added = 0, def = 0;

  g_variant_get (params, "(&siiii)", &mode, &rem, &target, &added, &def);
  apply_state (p, mode, rem);
}

static void
on_get_state_done (GObject *source, GAsyncResult *res, gpointer user_data)
{
  GWeakRef *wr = user_data;
  GtkWidget *si = g_weak_ref_get (wr);
  g_weak_ref_clear (wr);
  g_free (wr);

  GVariant *v = g_dbus_connection_call_finish (G_DBUS_CONNECTION (source), res, NULL);
  if (!v) {
    if (si)
      g_object_unref (si);
    return;
  }
  if (si) {
    AwakeSiPriv *p = g_object_get_qdata (G_OBJECT (si), priv_quark);
    if (p) {
      const gchar *mode = NULL;
      gint rem = 0, target = 0, added = 0, def = 0;
      g_variant_get (v, "(&siiii)", &mode, &rem, &target, &added, &def);
      apply_state (p, mode, rem);
    }
    g_object_unref (si);
  }
  g_variant_unref (v);
}

static void
on_name_appeared (GDBusConnection *conn, const gchar *name, const gchar *owner, gpointer user_data)
{
  AwakeSiPriv *p = user_data;
  GWeakRef *wr = g_new0 (GWeakRef, 1);
  g_weak_ref_init (wr, p->si);
  g_dbus_connection_call (conn,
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
on_name_vanished (GDBusConnection *conn, const gchar *name, gpointer user_data)
{
  AwakeSiPriv *p = user_data;
  apply_state (p, "idle", 0);
}

static void
on_bus_ready (GObject *source, GAsyncResult *res, gpointer user_data)
{
  GWeakRef *wr = user_data;
  GtkWidget *si = g_weak_ref_get (wr);
  g_weak_ref_clear (wr);
  g_free (wr);

  GDBusConnection *bus = g_bus_get_finish (res, NULL);
  if (!bus) {
    if (si)
      g_object_unref (si);
    return;
  }
  if (!si) {
    g_object_unref (bus);
    return;
  }
  AwakeSiPriv *p = g_object_get_qdata (G_OBJECT (si), priv_quark);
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
  g_object_unref (si);
}

static void
priv_free (gpointer data)
{
  AwakeSiPriv *p = data;
  if (p->watch_id)
    g_bus_unwatch_name (p->watch_id);
  if (p->bus && p->sig_id)
    g_dbus_connection_signal_unsubscribe (p->bus, p->sig_id);
  g_clear_object (&p->bus);
  g_free (p);
}

static void
awake_si_init (GTypeInstance *instance, gpointer g_class)
{
  GtkWidget *self = GTK_WIDGET (instance);
  AwakeSiPriv *p = g_new0 (AwakeSiPriv, 1);
  p->si = self;

  phosh_status_icon_set_pixel_size (self, 16);
  phosh_status_icon_set_icon_name (self, "preferences-system-time-symbolic");

  p->label = gtk_label_new ("");
  gtk_widget_set_margin_start (p->label, 4);
  gtk_widget_show (p->label);
  phosh_status_icon_set_extra_widget (self, p->label);

  /* Hidden when idle */
  gtk_widget_set_visible (self, FALSE);
  g_object_set_qdata_full (G_OBJECT (self), priv_quark, p, priv_free);

  GWeakRef *wr = g_new0 (GWeakRef, 1);
  g_weak_ref_init (wr, self);
  g_bus_get (G_BUS_TYPE_SESSION, NULL, on_bus_ready, wr);
}

static GType
masala_chai_awake_si_get_type (void)
{
  static GType type_id = 0;
  if (g_once_init_enter (&type_id)) {
    priv_quark = g_quark_from_static_string ("masala-chai-awake-si-priv");
    GType parent = phosh_status_icon_get_type ();
    GTypeQuery q;
    g_type_query (parent, &q);
    GType t = g_type_register_static_simple (parent,
                                             "MasalaChaiAwakeStatusIcon",
                                             q.class_size,
                                             NULL,
                                             q.instance_size,
                                             awake_si_init,
                                             0);
    g_once_init_leave (&type_id, t);
  }
  return type_id;
}

G_MODULE_EXPORT void
g_io_module_load (GIOModule *module)
{
  g_type_module_use (G_TYPE_MODULE (module));
  g_io_extension_point_implement ("phosh-status-icon-widget",
                                  masala_chai_awake_si_get_type (),
                                  "masala-chai-awake-status-icon",
                                  10);
}

G_MODULE_EXPORT void
g_io_module_unload (GIOModule *module)
{
}

G_MODULE_EXPORT char **
g_io_phosh_plugin_masala_chai_awake_status_icon_query (void)
{
  char *eps[] = { "phosh-status-icon-widget", NULL };
  return g_strdupv (eps);
}
