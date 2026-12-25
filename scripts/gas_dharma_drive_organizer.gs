/**
 * Google Apps Script — Dharma_Finished_Videos Subfolder Uploader & Retroactive Organizer
 *
 * วิธีใช้งาน (Copy & Paste ลงในโปรเจกต์ Google Apps Script ของ DHARMA_GAS_URL):
 * 1. นำฟังก์ชัน `getOrCreateNestedFolder_`, `inferDriveSubfolderFromFilename_`,
 *    `handleUploadEpisodeVideo_`, `handleUploadEpisodeImage_` และ `organizeExistingVideosInDrive`
 *    ไปวางในโปรเจกต์ Apps Script เดิมของคุณ
 * 2. ในฟังก์ชัน `doPost(e)` เดิม ให้ส่งต่อ 2 action นี้:
 *      if (data.action === 'upload_episode_video') return _jsonOut(handleUploadEpisodeVideo_(data));
 *      if (data.action === 'upload_episode_image') return _jsonOut(handleUploadEpisodeImage_(data));
 * 3. กด Deploy -> Manage deployments -> Edit -> New version เพื่อให้ Web App อัปเดต
 * 4. หากต้องการจัดระเบียบไฟล์ .mp4 เก่าที่กองอยู่หน้าแรกของ Dharma_Finished_Videos:
 *    เลือกฟังก์ชัน `organizeExistingVideosInDrive` บนแถบด้านบนแล้วกด Run ครั้งเดียว
 */

var ROOT_FINISHED_FOLDER = 'Dharma_Finished_Videos';
var DEFAULT_CHANNEL_SUBFOLDER = '10_Dharma_Studio_รันมือ';

/**
 * Router ตัวอย่างสำหรับ Web App (ใช้ร่วมกับ doPost(e) เดิมได้เลย)
 */
function doPost(e) {
  try {
    var data = JSON.parse((e && e.postData && e.postData.contents) ? e.postData.contents : '{}');
    var action = String(data.action || '').trim();
    if (action === 'upload_episode_video') {
      return _jsonOut(handleUploadEpisodeVideo_(data));
    }
    if (action === 'upload_episode_image') {
      return _jsonOut(handleUploadEpisodeImage_(data));
    }
    return _jsonOut({ ok: false, error: 'unknown_action: ' + action });
  } catch (err) {
    return _jsonOut({ ok: false, error: String(err) });
  }
}

/**
 * สร้างหรือดึงโฟลเดอร์ซ้อนหลายชั้นใต้ rootFolder (รองรับ path เช่น "02_พระไตรปิฎก_SuttaCentral/Drafts")
 */
function getOrCreateNestedFolder_(rootFolder, pathStr) {
  var current = rootFolder;
  var raw = String(pathStr || '').trim();
  if (!raw) return current;

  var parts = raw.split('/');
  for (var i = 0; i < parts.length; i++) {
    var seg = String(parts[i] || '').trim();
    if (!seg || seg === '.' || seg === '..') continue;
    var it = current.getFoldersByName(seg);
    current = it.hasNext() ? it.next() : current.createFolder(seg);
  }
  return current;
}

/**
 * ดึงหรือสร้างโฟลเดอร์หลัก Dharma_Finished_Videos
 */
function getRootFinishedFolder_() {
  var it = DriveApp.getFoldersByName(ROOT_FINISHED_FOLDER);
  return it.hasNext() ? it.next() : DriveApp.createFolder(ROOT_FINISHED_FOLDER);
}

/**
 * Handler สำหรับ action === "upload_episode_video"
 * บันทึกไฟล์ MP4 ลงใน Dharma_Finished_Videos/<data.subfolder>/ (รองรับโฟลเดอร์ซ้อน /Drafts)
 */
function handleUploadEpisodeVideo_(data) {
  var rootFolder = getRootFinishedFolder_();
  var filename = String(data.filename || ((data.episode_code || 'episode') + '.mp4')).trim();
  var subfolder = String(data.subfolder || '').trim();
  if (!subfolder) {
    subfolder = inferDriveSubfolderFromFilename_(filename, data.story_mode || '');
  }
  var targetFolder = getOrCreateNestedFolder_(rootFolder, subfolder);

  var bytes = Utilities.base64Decode(String(data.base64 || ''));
  var blob = Utilities.newBlob(bytes, 'video/mp4', filename);

  // แทนที่ไฟล์ชื่อเดิมถ้ามีอยู่แล้วในโฟลเดอร์ปลายทาง
  var existing = targetFolder.getFilesByName(filename);
  while (existing.hasNext()) {
    existing.next().setTrashed(true);
  }

  var file = targetFolder.createFile(blob);
  try {
    file.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);
  } catch (shareErr) {
    Logger.log('setSharing skipped: ' + shareErr);
  }

  return {
    ok: true,
    file_id: file.getId(),
    file_url: file.getUrl(),
    folder_url: targetFolder.getUrl(),
    subfolder: subfolder
  };
}

/**
 * Handler สำหรับ action === "upload_episode_image"
 * บันทึกภาพประกอบลงใน Dharma_Finished_Videos/<data.subfolder>/<episode_code>_images/
 */
function handleUploadEpisodeImage_(data) {
  var rootFolder = getRootFinishedFolder_();
  var episodeCode = String(data.episode_code || '').trim();
  var filename = String(data.filename || 'scene.jpg').trim();
  var mimeType = String(data.mime_type || 'image/jpeg').trim();
  var subfolder = String(data.subfolder || '').trim();
  if (!subfolder) {
    subfolder = inferDriveSubfolderFromFilename_(episodeCode || filename, data.story_mode || '');
  }
  var fullSubPath = episodeCode ? (subfolder + '/' + episodeCode + '_images') : subfolder;
  var targetFolder = getOrCreateNestedFolder_(rootFolder, fullSubPath);

  var bytes = Utilities.base64Decode(String(data.base64 || ''));
  var blob = Utilities.newBlob(bytes, mimeType, filename);

  var existing = targetFolder.getFilesByName(filename);
  while (existing.hasNext()) {
    existing.next().setTrashed(true);
  }

  var file = targetFolder.createFile(blob);
  return {
    ok: true,
    file_id: file.getId(),
    file_url: file.getUrl(),
    folder_url: targetFolder.getUrl(),
    subfolder: fullSubPath
  };
}

/**
 * วิเคราะห์โฟลเดอร์ปลายทาง (01_–92_ และ /Drafts) จากชื่อไฟล์หรือ story_mode
 */
function inferDriveSubfolderFromFilename_(filename, storyMode) {
  var nameUp = String(filename || '').trim().toUpperCase();
  var modeUp = String(storyMode || '').trim().toUpperCase();
  var baseFolder = DEFAULT_CHANNEL_SUBFOLDER;

  var modeMap = {
    'AUDIOBOOK': '01_ลูกถามแม่ตอบ_หนังสือเสียง',
    'DUAL_MOM_SON': '01_ลูกถามแม่ตอบ_หนังสือเสียง',
    'BOOK_FILE': '01_ลูกถามแม่ตอบ_หนังสือเสียง',
    'TRIPITAKA_SERIES': '02_พระไตรปิฎก_SuttaCentral',
    'GROUNDED_STORYTELLING': '02_พระไตรปิฎก_SuttaCentral',
    'SUTTACENTRAL': '02_พระไตรปิฎก_SuttaCentral',
    'SUTTACENTRAL_VERBATIM': '02_พระไตรปิฎก_SuttaCentral',
    'HISTORY_LONGFORM': '03_ประวัติศาสตร์ยาว_YouTube',
    'PROMPT_HISTORY': '03_ประวัติศาสตร์ยาว_YouTube',
    'ENGLISH_DIALOGUE_AB': '04_บทสนทนาอังกฤษ_AB',
    'DUAL_EN_AB': '04_บทสนทนาอังกฤษ_AB',
    'PSYCH_COMEDY_2D': '05_จิตวิทยาเรื่องรอบตัว_2D',
    'PSYCH_COMEDY': '05_จิตวิทยาเรื่องรอบตัว_2D',
    'DHARMA_FRIENDS_2D': '06_ธรรมะ2D_เณรน้อย_พี่ธรรม',
    'WALK_TON_FRIEND': '06_ธรรมะ2D_เณรน้อย_พี่ธรรม',
    'COMIC_TON_FRIEND': '06_ธรรมะ2D_เณรน้อย_พี่ธรรม',
    'WALK_NEN_DHARMA': '06_ธรรมะ2D_เณรน้อย_พี่ธรรม',
    'NEN_DHARMA_WALK': '06_ธรรมะ2D_เณรน้อย_พี่ธรรม',
    'SHADIAN_ASSET_DIRECTOR': '07_นิทาน2D_Shadian',
    'SHADIAN_2D': '07_นิทาน2D_Shadian',
    'ARCADE_ASMR': '08_เกมฟิสิกส์_ASMR',
    'PHYSICS_ASMR': '08_เกมฟิสิกส์_ASMR',
    'AUTO_ANIME': '09_อนิเมะเรื่องยาว_ตำนานลึกลับ',
    'ANIME': '09_อนิเมะเรื่องยาว_ตำนานลึกลับ',
    'ANIME_MYSTERY_LEGEND': '09_อนิเมะเรื่องยาว_ตำนานลึกลับ',
    'DHARMA_60S_PURE': '10_Dharma_Studio_รันมือ',
    'CLASSIC_STORY_PREMIUM': '10_Dharma_Studio_รันมือ',
    'HOOK_TRIPITAKA': '10_Dharma_Studio_รันมือ',
    'SURREAL_DHARMA_ART': '10_Dharma_Studio_รันมือ',
    'TON_FREESTYLE_TALK': '10_Dharma_Studio_รันมือ',
    'AUTO_COMPILATION': '92_รวมคลิปรายสัปดาห์'
  };

  if (modeUp && modeMap[modeUp]) {
    baseFolder = modeMap[modeUp];
  } else if (nameUp.indexOf('BOOK') === 0) {
    baseFolder = '01_ลูกถามแม่ตอบ_หนังสือเสียง';
  } else if (nameUp.indexOf('TIPITAKA') === 0 || nameUp.indexOf('SUTTA') === 0) {
    baseFolder = '02_พระไตรปิฎก_SuttaCentral';
  } else if (nameUp.indexOf('HIST') === 0) {
    baseFolder = '03_ประวัติศาสตร์ยาว_YouTube';
  } else if (nameUp.indexOf('ENAB') === 0) {
    baseFolder = '04_บทสนทนาอังกฤษ_AB';
  } else if (nameUp.indexOf('PSYCH') === 0) {
    baseFolder = '05_จิตวิทยาเรื่องรอบตัว_2D';
  } else if (
    nameUp.indexOf('WALK_') === 0 ||
    nameUp.indexOf('COMIC_') === 0 ||
    nameUp.indexOf('NEN_') === 0 ||
    nameUp.indexOf('DHARMA_FRIENDS') === 0
  ) {
    baseFolder = '06_ธรรมะ2D_เณรน้อย_พี่ธรรม';
  } else if (nameUp.indexOf('SHADIAN') === 0) {
    baseFolder = '07_นิทาน2D_Shadian';
  } else if (
    nameUp.indexOf('ARCADE') === 0 ||
    nameUp.indexOf('PHYSICS') === 0 ||
    nameUp.indexOf('MATH_') === 0 ||
    nameUp.indexOf('COOKING') === 0
  ) {
    baseFolder = '08_เกมฟิสิกส์_ASMR';
  } else if (nameUp.indexOf('COMPILATION') === 0) {
    baseFolder = '92_รวมคลิปรายสัปดาห์';
  } else if (
    nameUp.indexOf('PURE-') === 0 ||
    nameUp.indexOf('EP01_YEAR') === 0 ||
    nameUp.indexOf('RND-') === 0 ||
    nameUp.indexOf('DHARMA_') === 0
  ) {
    baseFolder = '10_Dharma_Studio_รันมือ';
  } else if (nameUp.indexOf('ANIME') === 0 || nameUp.indexOf('EP') === 0) {
    baseFolder = '09_อนิเมะเรื่องยาว_ตำนานลึกลับ';
  }

  if (nameUp.indexOf('_DRAFT') >= 0) {
    return baseFolder + '/Drafts';
  }
  return baseFolder;
}

/**
 * ฟังก์ชันกดรันครั้งเดียวเพื่อจัดระเบียบไฟล์ .mp4 เก่าที่วางอยู่หน้าแรกของ Dharma_Finished_Videos
 * ย้ายเข้าโฟลเดอร์ย่อย 01_–92_ (และ /Drafts ถ้าชื่อไฟล์มี _DRAFT) อัตโนมัติ
 */
function organizeExistingVideosInDrive() {
  var rootFolder = getRootFinishedFolder_();
  var files = rootFolder.getFiles();
  var movedCount = 0;
  var skippedCount = 0;
  var summary = {};

  while (files.hasNext()) {
    var file = files.next();
    var name = String(file.getName() || '');
    if (!/\.mp4$/i.test(name)) {
      skippedCount++;
      continue;
    }

    var targetPath = inferDriveSubfolderFromFilename_(name, '');
    var targetFolder = getOrCreateNestedFolder_(rootFolder, targetPath);

    if (typeof file.moveTo === 'function') {
      file.moveTo(targetFolder);
    } else {
      targetFolder.addFile(file);
      rootFolder.removeFile(file);
    }

    movedCount++;
    summary[targetPath] = (summary[targetPath] || 0) + 1;
    Logger.log('Moved: ' + name + ' -> ' + ROOT_FINISHED_FOLDER + '/' + targetPath);
  }

  Logger.log('=== Organize Complete ===');
  Logger.log('Moved MP4s: ' + movedCount + ' | Skipped non-MP4s: ' + skippedCount);
  Logger.log('Breakdown: ' + JSON.stringify(summary));
  return { ok: true, moved: movedCount, skipped: skippedCount, breakdown: summary };
}

function _jsonOut(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}
