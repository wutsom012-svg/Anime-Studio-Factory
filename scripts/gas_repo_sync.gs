/**
 * Deploy as Web App (Execute as: Me, Access: Anyone). Set Script Property SYNC_TOKEN.
 * Body: {token, action:"sync_files", root_folder:"Anime-Studio-Factory",
 *        files:[{path, status:"added|modified|deleted", content_b64}]}
 */
function doPost(e) {
  try {
    var req = JSON.parse(e.postData.contents);
    var expected = PropertiesService.getScriptProperties().getProperty('SYNC_TOKEN');
    if (!expected || req.token !== expected) return _json({ok: false, error: 'unauthorized'});
    if (req.action !== 'sync_files') return _json({ok: false, error: 'unknown action'});
    var root = _child(DriveApp.getRootFolder(), req.root_folder || 'Anime-Studio-Factory', true);
    var done = 0, errors = [];
    (req.files || []).forEach(function (f) {
      try {
        var parts = String(f.path).split('/').filter(String);
        if (!parts.length || parts.indexOf('..') >= 0) throw new Error('bad path');
        var name = parts.pop();
        var dir = root;
        for (var i = 0; i < parts.length; i++) dir = _child(dir, parts[i], f.status !== 'deleted');
        if (!dir) return;
        var it = dir.getFilesByName(name);
        if (f.status === 'deleted') {
          while (it.hasNext()) it.next().setTrashed(true);
        } else {
          var blob = Utilities.newBlob(Utilities.base64Decode(f.content_b64), 'text/plain', name);
          if (it.hasNext()) {
            var file = it.next();
            file.setContent(blob.getDataAsString('UTF-8'));
            while (it.hasNext()) it.next().setTrashed(true);
          } else {
            dir.createFile(blob);
          }
        }
        done++;
      } catch (err) { errors.push(f.path + ': ' + err); }
    });
    return _json({ok: errors.length === 0, synced: done, errors: errors});
  } catch (err) {
    return _json({ok: false, error: String(err)});
  }
}

function _child(parent, name, create) {
  var it = parent.getFoldersByName(name);
  if (it.hasNext()) return it.next();
  return create ? parent.createFolder(name) : null;
}

function _json(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}
