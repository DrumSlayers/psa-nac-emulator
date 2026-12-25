// SPDX-License-Identifier: GPL-3.0-or-later
/* Stands for the car's "VLow" persistence plugin (libpcl-plugin-vlow.so, libssw_vlow_plugin.so) in the
 * virtual NAC. The stock plugin talks to a daemon that needs /dev/vlow, a driver of the car: the daemon never
 * starts here, and every read of one of its keys (last application shown, ...) waits 12 s for it before the
 * program falls back on the default value. This one answers "no data" at once, so the same default is used.
 * Function names: the plugin interface of the GENIVI persistence client library. Return values: read in the
 * stock plugin (0xffbefff9 where it reports NO_DATA_FOR_KEY, 0xffbefff7 in its unimplemented entries). */
enum { NO_DATA = (int)0xffbefff9, UNSUPPORTED = (int)0xffbefff7 };

int plugin_init(void) { return 0; }
int plugin_deinit(void) { return 0; }
int plugin_sync(void) { return 0; }

int plugin_get_data(void) { return NO_DATA; }
int plugin_get_size(void) { return NO_DATA; }
int plugin_handle_open(void) { return NO_DATA; }
int plugin_handle_get_data(void) { return NO_DATA; }
int plugin_handle_get_size(void) { return NO_DATA; }

int plugin_handle_close(void) { return UNSUPPORTED; }
int plugin_handle_set_data(void) { return UNSUPPORTED; }
int plugin_set_data(void) { return UNSUPPORTED; }
int plugin_delete_data(void) { return UNSUPPORTED; }
int plugin_create_backup(void) { return UNSUPPORTED; }
int plugin_get_backup(void) { return UNSUPPORTED; }
int plugin_restore_backup(void) { return UNSUPPORTED; }
int plugin_get_status_notification_clbk(void) { return UNSUPPORTED; }
int plugin_get_keys_list_names(void) { return UNSUPPORTED; }
int plugin_get_keys_list_size(void) { return UNSUPPORTED; }
