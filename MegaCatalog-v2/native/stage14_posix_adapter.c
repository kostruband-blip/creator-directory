#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <node_api.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#if !defined(O_NOFOLLOW) || !defined(O_DIRECTORY) || !defined(O_CLOEXEC) || (O_NOFOLLOW == 0)
#error "Required POSIX descriptor guarantees (O_NOFOLLOW, O_DIRECTORY, O_CLOEXEC) are missing"
#endif
static napi_value throw_err(napi_env env, const char *code, const char *msg) {
  napi_throw_error(env, code, msg);
  return NULL;
}
static int get_fd_prop(napi_env env, napi_value obj, int *out_fd) {
  napi_value v; int32_t fd = -1;
  if (napi_get_named_property(env, obj, "fd", &v) != napi_ok) return -1;
  if (napi_get_value_int32(env, v, &fd) != napi_ok || fd < 0) return -1;
  *out_fd = (int)fd;
  return 0;
}
static int mark_fd_closed(napi_env env, napi_value obj) {
  napi_value neg;
  if (napi_create_int32(env, -1, &neg) != napi_ok) return -1;
  return napi_set_named_property(env, obj, "fd", neg) == napi_ok ? 0 : -1;
}
static napi_value fn_open_verified_run_dir(napi_env env, napi_callback_info info) {
  size_t argc = 2; napi_value argv[2];
  if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL) != napi_ok || argc != 2) return throw_err(env, "B06_POSIX_ARITY", "Expected (runDir, expectedRunDirId)");
  char path_buf[4096], exp_buf[256]; size_t path_len = 0, exp_len = 0;
  if (napi_get_value_string_utf8(env, argv[0], path_buf, sizeof(path_buf), &path_len) != napi_ok || path_len == 0 || path_buf[0] != 47) return throw_err(env, "B06_POSIX_BAD_RUN_DIR", "runDir must be an absolute POSIX path");
  if (napi_get_value_string_utf8(env, argv[1], exp_buf, sizeof(exp_buf), &exp_len) != napi_ok || exp_len == 0) return throw_err(env, "B06_POSIX_BAD_ID", "expectedRunDirId must be non-empty");
  int cur = open("/", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (cur < 0) return throw_err(env, "B06_POSIX_OPEN_ROOT", "Failed to open root directory");
  char *p = path_buf + 1;
  while (*p != 0) {
    while (*p == 47) p++;
    if (*p == 0) break;
    char *start = p;
    while (*p != 0 && *p != 47) p++;
    size_t seg_len = (size_t)(p - start); char saved = *p; *p = 0;
    if (seg_len == 0 || strcmp(start, ".") == 0 || strcmp(start, "..") == 0) { close(cur); return throw_err(env, "B06_POSIX_DOT_SEGMENT", "Dot segments are forbidden"); }
    int next = openat(cur, start, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    *p = saved;
    if (close(cur) != 0) { if (next >= 0) close(next); return throw_err(env, "B06_POSIX_CLOSE_DIR", "Failed to close intermediate dirfd"); }
    if (next < 0) return throw_err(env, "B06_POSIX_OPENAT_DIR", "Failed to open directory segment without following symlinks");
    cur = next;
  }
  struct stat st;
  if (fstat(cur, &st) != 0 || !S_ISDIR(st.st_mode) || st.st_dev == 0 || st.st_ino == 0) { close(cur); return throw_err(env, "B06_POSIX_FSTAT_DIR", "Invalid directory identity"); }
  char actual_id[128];
  snprintf(actual_id, sizeof(actual_id), "%llu:%llu", (unsigned long long)st.st_dev, (unsigned long long)st.st_ino);
  if (strcmp(actual_id, exp_buf) != 0) { close(cur); return throw_err(env, "B06_POSIX_RUN_DIR_MISMATCH", "runDir physical identity mismatch"); }
  napi_value out, v_fd, v_dev, v_ino;
  napi_create_object(env, &out); napi_create_int32(env, cur, &v_fd);
  napi_create_bigint_uint64(env, (uint64_t)st.st_dev, &v_dev); napi_create_bigint_uint64(env, (uint64_t)st.st_ino, &v_ino);
  napi_set_named_property(env, out, "fd", v_fd); napi_set_named_property(env, out, "dev", v_dev); napi_set_named_property(env, out, "ino", v_ino);
  return out;
}
static napi_value fn_create_exclusive_file(napi_env env, napi_callback_info info) {
  size_t argc = 2; napi_value argv[2];
  if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL) != napi_ok || argc != 2) return throw_err(env, "B06_POSIX_ARITY", "Expected (dirHandle, fileName)");
  int dir_fd = -1;
  if (get_fd_prop(env, argv[0], &dir_fd) != 0) return throw_err(env, "B06_POSIX_BAD_DIR_HANDLE", "Invalid dirHandle");
  char name[256]; size_t name_len = 0;
  if (napi_get_value_string_utf8(env, argv[1], name, sizeof(name), &name_len) != napi_ok || name_len == 0) return throw_err(env, "B06_POSIX_BAD_FILENAME", "Invalid fileName");
  if (strcmp(name, ".") == 0 || strcmp(name, "..") == 0 || strchr(name, 47) != NULL) return throw_err(env, "B06_POSIX_BAD_FILENAME", "fileName must be a single basename");
  int ffd = openat(dir_fd, name, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
  if (ffd < 0) return throw_err(env, (errno == EEXIST) ? "EEXIST" : "B06_POSIX_CREATE_FAILED", "openat exclusive create failed");
  struct stat st;
  if (fstat(ffd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_dev == 0 || st.st_ino == 0) { close(ffd); return throw_err(env, "B06_POSIX_FSTAT_FILE", "Invalid created file identity"); }
  char hex_id[64]; snprintf(hex_id, sizeof(hex_id), "0x%llx", (unsigned long long)st.st_ino);
  napi_value out, handle, v_fd, v_fid;
  napi_create_object(env, &handle); napi_create_int32(env, ffd, &v_fd); napi_set_named_property(env, handle, "fd", v_fd);
  napi_create_object(env, &out); napi_create_string_utf8(env, hex_id, NAPI_AUTO_LENGTH, &v_fid);
  napi_set_named_property(env, out, "handle", handle); napi_set_named_property(env, out, "fileId", v_fid);
  return out;
}
static napi_value fn_write_all(napi_env env, napi_callback_info info) {
  size_t argc = 2; napi_value argv[2];
  if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL) != napi_ok || argc != 2) return throw_err(env, "B06_POSIX_ARITY", "Expected (fileHandle, buffer)");
  int ffd = -1;
  if (get_fd_prop(env, argv[0], &ffd) != 0) return throw_err(env, "B06_POSIX_BAD_FILE_HANDLE", "Invalid fileHandle");
  void *data = NULL; size_t total = 0;
  if (napi_get_buffer_info(env, argv[1], &data, &total) != napi_ok) return throw_err(env, "B06_POSIX_BAD_BUFFER", "Expected Buffer");
  size_t off = 0; const uint8_t *bytes = (const uint8_t *)data;
  while (off < total) {
    ssize_t n = write(ffd, bytes + off, total - off);
    if (n < 0) { if (errno == EINTR) continue; return throw_err(env, "B06_POSIX_WRITE_FAILED", "write() failed"); }
    if (n == 0) return throw_err(env, "B06_POSIX_SHORT_WRITE", "write() returned 0");
    off += (size_t)n;
  }
  if (fsync(ffd) != 0) return throw_err(env, "B06_POSIX_FSYNC_FAILED", "fsync() failed");
  napi_value res; napi_create_uint32(env, (uint32_t)off, &res); return res;
}
static napi_value fn_close_generic(napi_env env, napi_callback_info info) {
  size_t argc = 1; napi_value argv[1];
  if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL) != napi_ok || argc != 1) return throw_err(env, "B06_POSIX_ARITY", "Expected (handle)");
  int fd = -1;
  if (get_fd_prop(env, argv[0], &fd) != 0) return throw_err(env, "B06_POSIX_BAD_HANDLE", "Invalid or already closed handle");
  mark_fd_closed(env, argv[0]);
  if (close(fd) != 0) return throw_err(env, "B06_POSIX_CLOSE_FAILED", "close() failed");
  napi_value undef; napi_get_undefined(env, &undef); return undef;
}
static napi_value init(napi_env env, napi_value exports) {
  napi_value v_plat, v_true;
  napi_create_string_utf8(env, "posix", NAPI_AUTO_LENGTH, &v_plat); napi_get_boolean(env, true, &v_true);
  napi_set_named_property(env, exports, "platform", v_plat);
  napi_set_named_property(env, exports, "hasOpenat", v_true); napi_set_named_property(env, exports, "hasONoFollow", v_true);
  napi_set_named_property(env, exports, "hasODirectory", v_true); napi_set_named_property(env, exports, "hasOCloexec", v_true);
  napi_property_descriptor desc[] = {
    { "openVerifiedRunDir", NULL, fn_open_verified_run_dir, NULL, NULL, NULL, napi_default, NULL },
    { "createExclusiveFile", NULL, fn_create_exclusive_file, NULL, NULL, NULL, napi_default, NULL },
    { "writeAll", NULL, fn_write_all, NULL, NULL, NULL, napi_default, NULL },
    { "closeFile", NULL, fn_close_generic, NULL, NULL, NULL, napi_default, NULL },
    { "closeDir", NULL, fn_close_generic, NULL, NULL, NULL, napi_default, NULL }
  };
  napi_define_properties(env, exports, sizeof(desc) / sizeof(desc[0]), desc);
  return exports;
}
NAPI_MODULE(NODE_GYP_MODULE_NAME, init)
