/******/ (function(modules) { // webpackBootstrap
/******/ 	// install a JSONP callback for chunk loading
/******/ 	function webpackJsonpCallback(data) {
/******/ 		var chunkIds = data[0];
/******/ 		var moreModules = data[1];
/******/ 		var executeModules = data[2];
/******/
/******/ 		// add "moreModules" to the modules object,
/******/ 		// then flag all "chunkIds" as loaded and fire callback
/******/ 		var moduleId, chunkId, i = 0, resolves = [];
/******/ 		for(;i < chunkIds.length; i++) {
/******/ 			chunkId = chunkIds[i];
/******/ 			if(installedChunks[chunkId]) {
/******/ 				resolves.push(installedChunks[chunkId][0]);
/******/ 			}
/******/ 			installedChunks[chunkId] = 0;
/******/ 		}
/******/ 		for(moduleId in moreModules) {
/******/ 			if(Object.prototype.hasOwnProperty.call(moreModules, moduleId)) {
/******/ 				modules[moduleId] = moreModules[moduleId];
/******/ 			}
/******/ 		}
/******/ 		if(parentJsonpFunction) parentJsonpFunction(data);
/******/
/******/ 		while(resolves.length) {
/******/ 			resolves.shift()();
/******/ 		}
/******/
/******/ 		// add entry modules from loaded chunk to deferred list
/******/ 		deferredModules.push.apply(deferredModules, executeModules || []);
/******/
/******/ 		// run deferred modules when all chunks ready
/******/ 		return checkDeferredModules();
/******/ 	};
/******/ 	function checkDeferredModules() {
/******/ 		var result;
/******/ 		for(var i = 0; i < deferredModules.length; i++) {
/******/ 			var deferredModule = deferredModules[i];
/******/ 			var fulfilled = true;
/******/ 			for(var j = 1; j < deferredModule.length; j++) {
/******/ 				var depId = deferredModule[j];
/******/ 				if(installedChunks[depId] !== 0) fulfilled = false;
/******/ 			}
/******/ 			if(fulfilled) {
/******/ 				deferredModules.splice(i--, 1);
/******/ 				result = __webpack_require__(__webpack_require__.s = deferredModule[0]);
/******/ 			}
/******/ 		}
/******/ 		return result;
/******/ 	}
/******/
/******/ 	// The module cache
/******/ 	var installedModules = {};
/******/
/******/ 	// object to store loaded and loading chunks
/******/ 	// undefined = chunk not loaded, null = chunk preloaded/prefetched
/******/ 	// Promise = chunk loading, 0 = chunk loaded
/******/ 	var installedChunks = {
/******/ 		"pages/challenges": 0
/******/ 	};
/******/
/******/ 	var deferredModules = [];
/******/
/******/ 	// The require function
/******/ 	function __webpack_require__(moduleId) {
/******/
/******/ 		// Check if module is in cache
/******/ 		if(installedModules[moduleId]) {
/******/ 			return installedModules[moduleId].exports;
/******/ 		}
/******/ 		// Create a new module (and put it into the cache)
/******/ 		var module = installedModules[moduleId] = {
/******/ 			i: moduleId,
/******/ 			l: false,
/******/ 			exports: {}
/******/ 		};
/******/
/******/ 		// Execute the module function
/******/ 		modules[moduleId].call(module.exports, module, module.exports, __webpack_require__);
/******/
/******/ 		// Flag the module as loaded
/******/ 		module.l = true;
/******/
/******/ 		// Return the exports of the module
/******/ 		return module.exports;
/******/ 	}
/******/
/******/
/******/ 	// expose the modules object (__webpack_modules__)
/******/ 	__webpack_require__.m = modules;
/******/
/******/ 	// expose the module cache
/******/ 	__webpack_require__.c = installedModules;
/******/
/******/ 	// define getter function for harmony exports
/******/ 	__webpack_require__.d = function(exports, name, getter) {
/******/ 		if(!__webpack_require__.o(exports, name)) {
/******/ 			Object.defineProperty(exports, name, { enumerable: true, get: getter });
/******/ 		}
/******/ 	};
/******/
/******/ 	// define __esModule on exports
/******/ 	__webpack_require__.r = function(exports) {
/******/ 		if(typeof Symbol !== 'undefined' && Symbol.toStringTag) {
/******/ 			Object.defineProperty(exports, Symbol.toStringTag, { value: 'Module' });
/******/ 		}
/******/ 		Object.defineProperty(exports, '__esModule', { value: true });
/******/ 	};
/******/
/******/ 	// create a fake namespace object
/******/ 	// mode & 1: value is a module id, require it
/******/ 	// mode & 2: merge all properties of value into the ns
/******/ 	// mode & 4: return value when already ns object
/******/ 	// mode & 8|1: behave like require
/******/ 	__webpack_require__.t = function(value, mode) {
/******/ 		if(mode & 1) value = __webpack_require__(value);
/******/ 		if(mode & 8) return value;
/******/ 		if((mode & 4) && typeof value === 'object' && value && value.__esModule) return value;
/******/ 		var ns = Object.create(null);
/******/ 		__webpack_require__.r(ns);
/******/ 		Object.defineProperty(ns, 'default', { enumerable: true, value: value });
/******/ 		if(mode & 2 && typeof value != 'string') for(var key in value) __webpack_require__.d(ns, key, function(key) { return value[key]; }.bind(null, key));
/******/ 		return ns;
/******/ 	};
/******/
/******/ 	// getDefaultExport function for compatibility with non-harmony modules
/******/ 	__webpack_require__.n = function(module) {
/******/ 		var getter = module && module.__esModule ?
/******/ 			function getDefault() { return module['default']; } :
/******/ 			function getModuleExports() { return module; };
/******/ 		__webpack_require__.d(getter, 'a', getter);
/******/ 		return getter;
/******/ 	};
/******/
/******/ 	// Object.prototype.hasOwnProperty.call
/******/ 	__webpack_require__.o = function(object, property) { return Object.prototype.hasOwnProperty.call(object, property); };
/******/
/******/ 	// __webpack_public_path__
/******/ 	__webpack_require__.p = "/themes/core/static/js";
/******/
/******/ 	var jsonpArray = window["webpackJsonp"] = window["webpackJsonp"] || [];
/******/ 	var oldJsonpFunction = jsonpArray.push.bind(jsonpArray);
/******/ 	jsonpArray.push = webpackJsonpCallback;
/******/ 	jsonpArray = jsonpArray.slice();
/******/ 	for(var i = 0; i < jsonpArray.length; i++) webpackJsonpCallback(jsonpArray[i]);
/******/ 	var parentJsonpFunction = oldJsonpFunction;
/******/
/******/
/******/ 	// add entry module to deferred list
/******/ 	deferredModules.push(["./CTFd/themes/core/assets/js/pages/challenges.js","helpers","vendor","default~pages/challenges~pages/main~pages/notifications~pages/scoreboard~pages/settings~pages/setup~~6822bf1f"]);
/******/ 	// run deferred modules when ready
/******/ 	return checkDeferredModules();
/******/ })
/************************************************************************/
/******/ ({

/***/ "./CTFd/themes/core/assets/js/pages/challenges.js":
/*!********************************************************!*\
  !*** ./CTFd/themes/core/assets/js/pages/challenges.js ***!
  \********************************************************/
/*! no static exports found */
/***/ (function(module, exports, __webpack_require__) {
var __create = Object.create;
var __defProp = Object.defineProperty;
var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __getProtoOf = Object.getPrototypeOf;
var __hasOwnProp = Object.prototype.hasOwnProperty;
var __copyProps = (to, from, except, desc) => {
  if (from && typeof from === "object" || typeof from === "function") {
    for (let key of __getOwnPropNames(from))
      if (!__hasOwnProp.call(to, key) && key !== except)
        __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
  }
  return to;
};
var __toESM = (mod, isNodeMode, target) => (target = mod != null ? __create(__getProtoOf(mod)) : {}, __copyProps(
  // If the importer is in node compatibility mode or this is not an ESM
  // file that has been converted to a CommonJS file using a Babel-
  // compatible transform (i.e. "__esModule" has not been set), then set
  // "default" to the CommonJS "module.exports" for node compatibility.
  isNodeMode || !mod || !mod.__esModule ? __defProp(target, "default", { value: mod, enumerable: true }) : target,
  mod
));
var import_main = __webpack_require__("./CTFd/themes/core/assets/js/pages/main.js");
var import_tab = __webpack_require__("./node_modules/bootstrap/js/dist/tab.js");
var import_ezq = __webpack_require__("./CTFd/themes/core/assets/js/ezq.js");
var import_utils = __webpack_require__("./CTFd/themes/core/assets/js/utils.js");
var import_dayjs = __toESM(__webpack_require__("./node_modules/dayjs/dayjs.min.js"));
var import_relativeTime = __toESM(__webpack_require__("./node_modules/dayjs/plugin/relativeTime.js"));
var import_jquery = __toESM(__webpack_require__("./node_modules/jquery/dist/jquery.js"));
var import_CTFd = __toESM(__webpack_require__("./CTFd/themes/core/assets/js/CTFd.js"));
var import_config = __toESM(__webpack_require__("./CTFd/themes/core/assets/js/config.js"));
var import_highlight = __toESM(__webpack_require__("./node_modules/highlight.js/lib/index.js"));
import_dayjs.default.extend(import_relativeTime.default);
import_CTFd.default._internal.challenge = {};
let challenges = [];
let solves = [];
let challengeRequest = 0;
let challengeLoad = Promise.resolve();
const moduleBoard = document.querySelector("#challenges-board[data-module-id]");
const moduleChallengeIds = moduleBoard ? JSON.parse(moduleBoard.dataset.moduleChallengeIds || "[]") : [];
const naturalModuleSort = moduleBoard && moduleBoard.dataset.moduleSort === "natural_asc";
function releaseOwlPanel() {
  if (typeof window.resetOwlTimer === "function") {
    window.resetOwlTimer();
  }
  window.owl_last_challenge_id = null;
  window.owl_manage_owner_user_id = void 0;
}
const loadChal = (id) => {
  const chal = import_jquery.default.grep(challenges, (chal2) => chal2.id == id)[0];
  if (!chal) return;
  if (chal.type === "hidden") {
    (0, import_ezq.ezAlert)({
      title: "Challenge Hidden!",
      body: "You haven't unlocked this challenge yet!",
      button: "Got it!"
    });
    return;
  }
  displayChal(chal);
};
const loadChalByName = (name) => {
  let idx = name.lastIndexOf("-");
  let pieces = [name.slice(0, idx), name.slice(idx + 1)];
  let id = pieces[1];
  const chal = import_jquery.default.grep(challenges, (chal2) => chal2.id == id)[0];
  displayChal(chal);
};
const displayChal = (chal) => {
  if (!chal) return Promise.resolve();
  const request = ++challengeRequest;
  releaseOwlPanel();
  challengeLoad = challengeLoad.catch(() => {
  }).then(async () => {
    if (request !== challengeRequest) return;
    const response = await import_CTFd.default.api.get_challenge({ challengeId: chal.id });
    if (request !== challengeRequest) return;
    import_CTFd.default._internal.challenge = {};
    await import_jquery.default.getScript(import_config.default.urlRoot + response.data.type_data.scripts.view);
    if (request !== challengeRequest) return;
    const challenge = import_CTFd.default._internal.challenge;
    (0, import_jquery.default)("#challenge-window").empty();
    challenge.data = response.data;
    challenge.preRender();
    (0, import_jquery.default)("#challenge-window").append(challenge.data.view);
    (0, import_jquery.default)("#challenge-window #challenge-input").addClass("form-control");
    (0, import_jquery.default)("#challenge-window #challenge-submit").addClass(
      "btn btn-md btn-outline-secondary float-right"
    );
    let modal = (0, import_jquery.default)("#challenge-window").find(".modal-dialog");
    if (window.init.theme_settings && window.init.theme_settings.challenge_window_size) {
      switch (window.init.theme_settings.challenge_window_size) {
        case "sm":
          modal.addClass("modal-sm");
          break;
        case "lg":
          modal.addClass("modal-lg");
          break;
        case "xl":
          modal.addClass("modal-xl");
          break;
        default:
          break;
      }
    }
    (0, import_jquery.default)(".challenge-solves").click(function(_event) {
      getSolves((0, import_jquery.default)("#challenge-id").val());
    });
    (0, import_jquery.default)("#challenge-window .nav-tabs a").click(function(event) {
      event.preventDefault();
      (0, import_jquery.default)(this).tab("show");
    });
    (0, import_jquery.default)(".load-hint").on("click", function(_event) {
      loadHint((0, import_jquery.default)(this).data("hint-id"));
    });
    (0, import_jquery.default)("#challenge-submit").click(function(event) {
      event.preventDefault();
      (0, import_jquery.default)("#challenge-submit").addClass("disabled-button");
      (0, import_jquery.default)("#challenge-submit").prop("disabled", true);
      import_CTFd.default._internal.challenge.submit().then(renderSubmissionResponse).then(loadChals).then(markSolves);
    });
    (0, import_jquery.default)("#challenge-input").keyup((event) => {
      if (event.keyCode == 13) {
        (0, import_jquery.default)("#challenge-submit").click();
      }
    });
    challenge.postRender();
    (0, import_jquery.default)("#challenge-window").find("pre code").each(function(_idx) {
      import_highlight.default.highlightBlock(this);
    });
    window.location.replace(
      window.location.href.split("#")[0] + `#${chal.name}-${chal.id}`
    );
    (0, import_jquery.default)("#challenge-window").modal();
  });
  return challengeLoad;
};
function renderSubmissionResponse(response) {
  const result = response.data;
  const result_message = (0, import_jquery.default)("#result-message");
  const result_notification = (0, import_jquery.default)("#result-notification");
  const answer_input = (0, import_jquery.default)("#challenge-input");
  result_notification.removeClass();
  result_message.text(result.message);
  if (result.status === "authentication_required") {
    window.location = import_CTFd.default.config.urlRoot + "/login?next=" + import_CTFd.default.config.urlRoot + window.location.pathname + window.location.hash;
    return;
  } else if (result.status === "incorrect") {
    result_notification.addClass(
      "alert alert-danger alert-dismissable text-center"
    );
    result_notification.slideDown();
    answer_input.removeClass("correct");
    answer_input.addClass("wrong");
    setTimeout(function() {
      answer_input.removeClass("wrong");
    }, 3e3);
  } else if (result.status === "correct") {
    result_notification.addClass(
      "alert alert-success alert-dismissable text-center"
    );
    result_notification.slideDown();
    if ((0, import_jquery.default)(".challenge-solves").text().trim()) {
      (0, import_jquery.default)(".challenge-solves").text(
        parseInt(
          (0, import_jquery.default)(".challenge-solves").text().split(" ")[0]
        ) + 1 + " Solves"
      );
    }
    answer_input.val("");
    answer_input.removeClass("wrong");
    answer_input.addClass("correct");
  } else if (result.status === "already_solved") {
    result_notification.addClass(
      "alert alert-info alert-dismissable text-center"
    );
    result_notification.slideDown();
    answer_input.addClass("correct");
  } else if (result.status === "paused") {
    result_notification.addClass(
      "alert alert-warning alert-dismissable text-center"
    );
    result_notification.slideDown();
  } else if (result.status === "ratelimited") {
    result_notification.addClass(
      "alert alert-warning alert-dismissable text-center"
    );
    result_notification.slideDown();
    answer_input.addClass("too-fast");
    setTimeout(function() {
      answer_input.removeClass("too-fast");
    }, 3e3);
  }
  setTimeout(function() {
    result_notification.slideUp();
    (0, import_jquery.default)("#challenge-submit").removeClass("disabled-button");
    (0, import_jquery.default)("#challenge-submit").prop("disabled", false);
  }, 3e3);
}
function markSolves() {
  challenges.map((challenge) => {
    if (challenge.solved_by_me) {
      const btn = (0, import_jquery.default)(`button[value="${challenge.id}"]`);
      btn.addClass("solved-challenge");
      btn.prepend("<i class='fas fa-check corner-button-check'></i>");
    }
  });
}
function getSolves(id) {
  return import_CTFd.default.api.get_challenge_solves({ challengeId: id }).then((response) => {
    const data = response.data;
    (0, import_jquery.default)(".challenge-solves").text(parseInt(data.length) + " Solves");
    const box = (0, import_jquery.default)("#challenge-solves-names");
    box.empty();
    for (let i = 0; i < data.length; i++) {
      const id2 = data[i].account_id;
      const name = data[i].name;
      const date = (0, import_dayjs.default)(data[i].date).fromNow();
      const account_url = data[i].account_url;
      box.append(
        '<tr><td><a href="{0}">{2}</td><td>{3}</td></tr>'.format(
          account_url,
          id2,
          (0, import_utils.htmlEntities)(name),
          date
        )
      );
    }
  });
}
function loadChals() {
  const parameters = moduleBoard ? { $queryParameters: { ctfd_modules: "1", module_id: moduleBoard.dataset.moduleId } } : {};
  return import_CTFd.default.api.get_challenge_list(parameters).then(function(response) {
    const categories = [];
    const $challenges_board = (0, import_jquery.default)("#challenges-board");
    challenges = moduleBoard ? response.data.filter((challenge) => moduleChallengeIds.includes(challenge.id)) : response.data;
    if (naturalModuleSort) {
      challenges.sort(
        (a, b) => String(a.name || "").localeCompare(String(b.name || ""), void 0, { numeric: true })
      );
    }
    const emptyMessage = document.getElementById("module-empty");
    if (emptyMessage) emptyMessage.hidden = challenges.length > 0;
    $challenges_board.empty();
    for (let i = challenges.length - 1; i >= 0; i--) {
      if (import_jquery.default.inArray(challenges[i].category, categories) == -1) {
        categories.push(challenges[i].category);
      }
    }
    if (naturalModuleSort) {
      categories.sort(
        (a, b) => String(a || "").localeCompare(String(b || ""), void 0, { numeric: true })
      );
    }
    for (const category of categories) {
      const categoryid = category.replace(/ /g, "-").hashCode();
      const categoryrow = (0, import_jquery.default)(
        '<div id="{0}-row" class="pt-5">'.format(categoryid) + '<div class="category-header col-md-12 mb-3"></div><div class="category-challenges col-md-12"><div class="challenges-row col-md-12"></div></div></div>'
      );
      categoryrow.find(".category-header").append((0, import_jquery.default)("<h3>").text(category));
      $challenges_board.append(categoryrow);
    }
    for (let i = 0; i <= challenges.length - 1; i++) {
      const chalinfo = challenges[i];
      const chalid = chalinfo.name.replace(/ /g, "-").hashCode();
      const catid = chalinfo.category.replace(/ /g, "-").hashCode();
      const chalwrap = (0, import_jquery.default)(
        "<div id='{0}' class='col-md-3 d-inline-block'></div>".format(chalid)
      );
      let chalbutton;
      if (solves.indexOf(chalinfo.id) == -1) {
        chalbutton = (0, import_jquery.default)(
          "<button class='btn btn-dark challenge-button w-100 text-truncate pt-3 pb-3 mb-2' value='{0}'></button>".format(
            chalinfo.id
          )
        );
      } else {
        chalbutton = (0, import_jquery.default)(
          "<button class='btn btn-dark challenge-button solved-challenge w-100 text-truncate pt-3 pb-3 mb-2' value='{0}'><i class='fas fa-check corner-button-check'></i></button>".format(
            chalinfo.id
          )
        );
      }
      const chalheader = (0, import_jquery.default)("<p>{0}</p>".format(chalinfo.name));
      const chalscore = (0, import_jquery.default)("<span>{0}</span>".format(chalinfo.value));
      for (let j = 0; j < chalinfo.tags.length; j++) {
        const tag = "tag-" + chalinfo.tags[j].value.replace(/ /g, "-");
        chalwrap.addClass(tag);
      }
      chalbutton.append(chalheader);
      chalbutton.append(chalscore);
      chalwrap.append(chalbutton);
      (0, import_jquery.default)("#" + catid + "-row").find(".category-challenges > .challenges-row").append(chalwrap);
    }
    (0, import_jquery.default)(".challenge-button").click(function(_event) {
      loadChal(this.value);
    });
  });
}
function update() {
  return loadChals().then(markSolves);
}
(0, import_jquery.default)(() => {
  update().then(() => {
    if (window.location.hash.length > 0) {
      loadChalByName(decodeURIComponent(window.location.hash.substring(1)));
    }
  });
  (0, import_jquery.default)("#challenge-input").keyup(function(event) {
    if (event.keyCode == 13) {
      (0, import_jquery.default)("#challenge-submit").click();
    }
  });
  (0, import_jquery.default)(".nav-tabs a").click(function(event) {
    event.preventDefault();
    (0, import_jquery.default)(this).tab("show");
  });
  (0, import_jquery.default)("#challenge-window").on("hidden.bs.modal", function(_event) {
    (0, import_jquery.default)(".nav-tabs a:first").tab("show");
    history.replaceState("", window.document.title, window.location.pathname);
  });
  (0, import_jquery.default)(".challenge-solves").click(function(_event) {
    getSolves((0, import_jquery.default)("#challenge-id").val());
  });
  (0, import_jquery.default)("#challenge-window").on("hide.bs.modal", function(_event) {
    challengeRequest += 1;
    releaseOwlPanel();
    (0, import_jquery.default)("#challenge-input").removeClass("wrong");
    (0, import_jquery.default)("#challenge-input").removeClass("correct");
    (0, import_jquery.default)("#incorrect-key").slideUp();
    (0, import_jquery.default)("#correct-key").slideUp();
    (0, import_jquery.default)("#already-solved").slideUp();
    (0, import_jquery.default)("#too-fast").slideUp();
  });
  (0, import_jquery.default)(document).on("hidden.bs.modal", "#owl-instances-modal", function(event) {
    if (!event.originalEvent) {
      this.dispatchEvent(new Event("hidden.bs.modal"));
    }
  });
});
setInterval(update, 3e5);
const displayHint = (data) => {
  (0, import_ezq.ezAlert)({
    title: "Hint",
    body: data.html,
    button: "Got it!"
  });
};
const displayUnlock = (id) => {
  (0, import_ezq.ezQuery)({
    title: "Unlock Hint?",
    body: "Are you sure you want to open this hint?",
    success: () => {
      const params = {
        target: id,
        type: "hints"
      };
      import_CTFd.default.api.post_unlock_list({}, params).then((response) => {
        if (response.success) {
          import_CTFd.default.api.get_hint({ hintId: id }).then((response2) => {
            displayHint(response2.data);
          });
          return;
        }
        (0, import_ezq.ezAlert)({
          title: "Error",
          body: response.errors.score,
          button: "Got it!"
        });
      });
    }
  });
};
const loadHint = (id) => {
  import_CTFd.default.api.get_hint({ hintId: id }).then((response) => {
    if (response.data.content) {
      displayHint(response.data);
      return;
    }
    displayUnlock(id);
  });
};

})

/******/ });