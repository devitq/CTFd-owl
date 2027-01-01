import Alpine from "alpinejs";
import dayjs from "dayjs";

import CTFd from "./index";

import { Modal, Tab, Tooltip } from "bootstrap";
import highlight from "./theme/highlight";

let challengeRequest = 0;
let challengeLoad = Promise.resolve();

function releaseOwlPanel() {
  if (typeof window.resetOwlTimer === "function") {
    window.resetOwlTimer();
  }
  window.owl_last_challenge_id = null;
  window.owl_manage_owner_user_id = undefined;
}

function addTargetBlank(html) {
  let dom = new DOMParser();
  let view = dom.parseFromString(html, "text/html");
  let links = view.querySelectorAll('a[href*="://"]');
  links.forEach(link => {
    link.setAttribute("target", "_blank");
  });
  return view.documentElement.outerHTML;
}

window.Alpine = Alpine;

Alpine.store("challenge", {
  data: {
    view: "",
  },
});

Alpine.data("Hint", () => ({
  id: null,
  html: null,

  async showHint(event) {
    if (event.target.open) {
      let response = await CTFd.pages.challenge.loadHint(this.id);
      let hint = response.data;
      if (hint.content) {
        this.html = addTargetBlank(hint.html);
      } else {
        let answer = await CTFd.pages.challenge.displayUnlock(this.id);
        if (answer) {
          let unlock = await CTFd.pages.challenge.loadUnlock(this.id);

          if (unlock.success) {
            let response = await CTFd.pages.challenge.loadHint(this.id);
            let hint = response.data;
            this.html = addTargetBlank(hint.html);
          } else {
            event.target.open = false;
            CTFd._functions.challenge.displayUnlockError(unlock);
          }
        } else {
          event.target.open = false;
        }
      }
    }
  },
}));

Alpine.data("Challenge", () => ({
  id: null,
  next_id: null,
  submission: "",
  tab: null,
  solves: [],
  response: null,
  share_url: null,
  max_attempts: 0,
  attempts: 0,

  async init() {
    highlight();
  },

  getStyles() {
    let styles = {
      "modal-dialog": true,
    };
    try {
      let size = CTFd.config.themeSettings.challenge_window_size;
      switch (size) {
        case "sm":
          styles["modal-sm"] = true;
          break;
        case "lg":
          styles["modal-lg"] = true;
          break;
        case "xl":
          styles["modal-xl"] = true;
          break;
        default:
          break;
      }
    } catch (error) {
      // Ignore errors with challenge window size
      console.log("Error processing challenge_window_size");
      console.log(error);
    }
    return styles;
  },

  async showChallenge() {
    new Tab(this.$el).show();
  },

  async showSolves() {
    this.solves = await CTFd.pages.challenge.loadSolves(this.id);
    this.solves.forEach(solve => {
      solve.date = dayjs(solve.date).format("MMMM Do, h:mm:ss A");
      return solve;
    });
    new Tab(this.$el).show();
  },

  getNextId() {
    let data = Alpine.store("challenge").data;
    return data.next_id;
  },

  async nextChallenge() {
    let modal = Modal.getOrCreateInstance("[x-ref='challengeWindow']");

    // TODO: Get rid of this private attribute access
    // See https://github.com/twbs/bootstrap/issues/31266
    modal._element.addEventListener(
      "hidden.bs.modal",
      event => {
        // Dispatch load-challenge event to call loadChallenge in the ChallengeBoard
        Alpine.nextTick(() => {
          this.$dispatch("load-challenge", this.getNextId());
        });
      },
      { once: true },
    );
    modal.hide();
  },

  async getShareUrl() {
    let body = {
      type: "solve",
      challenge_id: this.id,
    };
    const response = await CTFd.fetch("/api/v1/shares", {
      method: "POST",
      body: JSON.stringify(body),
    });
    const data = await response.json();
    const url = data["data"]["url"];
    this.share_url = url;
  },

  copyShareUrl() {
    navigator.clipboard.writeText(this.share_url);
    let t = Tooltip.getOrCreateInstance(this.$el);
    t.enable();
    t.show();
    setTimeout(() => {
      t.hide();
      t.disable();
    }, 2000);
  },

  async submitChallenge() {
    this.response = await CTFd.pages.challenge.submitChallenge(
      this.id,
      this.submission,
    );

    await this.renderSubmissionResponse();
  },

  async renderSubmissionResponse() {
    if (this.response.data.status === "correct") {
      this.submission = "";
    }

    // Increment attempts counter
    if (this.max_attempts > 0 && this.response.data.status != "already_solved") {
      this.attempts += 1;
    }

    // Dispatch load-challenges event to call loadChallenges in the ChallengeBoard
    this.$dispatch("load-challenges");
  },
}));

Alpine.data("ChallengeBoard", () => ({
  loaded: false,
  challenges: [],
  challenge: null,
  moduleId: null,
  moduleChallengeIds: [],
  moduleSort: null,

  async init() {
    this.moduleId = this.$el.dataset.moduleId || null;
    this.moduleChallengeIds = JSON.parse(this.$el.dataset.moduleChallengeIds || "[]");
    this.moduleSort = this.$el.dataset.moduleSort || null;
    const challengeWindow = document.getElementById("challenge-window");
    challengeWindow.addEventListener("hide.bs.modal", () => {
      challengeRequest += 1;
      releaseOwlPanel();
    });
    challengeWindow.addEventListener("hidden.bs.modal", () => {
      history.replaceState(
        null,
        null,
        window.location.pathname + window.location.search,
      );
    });
    this.challenges = await this.getBoardChallenges();
    this.loaded = true;

    if (window.location.hash) {
      let chalHash = decodeURIComponent(window.location.hash.substring(1));
      let idx = chalHash.lastIndexOf("-");
      if (idx >= 0) {
        let pieces = [chalHash.slice(0, idx), chalHash.slice(idx + 1)];
        let id = pieces[1];
        await this.loadChallenge(id);
      }
    }
  },

  async getBoardChallenges() {
    if (!this.moduleId) {
      return CTFd.pages.challenges.getChallenges();
    }

    const query = new URLSearchParams({
      ctfd_modules: "1",
      module_id: this.moduleId,
    });
    const response = await CTFd.fetch(`/api/v1/challenges?${query}`);
    const payload = await response.json();
    return (payload.data || []).filter(challenge =>
      this.moduleChallengeIds.includes(challenge.id),
    );
  },

  getCategories() {
    const categories = [];

    this.challenges.forEach(challenge => {
      const { category } = challenge;

      if (!categories.includes(category)) {
        categories.push(category);
      }
    });

    if (this.moduleSort === "natural_asc") {
      return categories.sort((a, b) =>
        String(a || "").localeCompare(String(b || ""), undefined, { numeric: true }),
      );
    }

    try {
      const f = CTFd.config.themeSettings.challenge_category_order;
      if (f) {
        const getSort = new Function(`return (${f})`);
        categories.sort(getSort());
      }
    } catch (error) {
      // Ignore errors with theme category sorting
      console.log("Error running challenge_category_order function");
      console.log(error);
    }

    return categories;
  },

  getChallenges(category) {
    let challenges = this.challenges;

    if (category !== null) {
      challenges = this.challenges.filter(challenge => challenge.category === category);
    }

    if (this.moduleSort === "natural_asc") {
      return challenges.slice().sort((a, b) =>
        String(a.name || "").localeCompare(String(b.name || ""), undefined, { numeric: true }),
      );
    }

    try {
      const f = CTFd.config.themeSettings.challenge_order;
      if (f) {
        const getSort = new Function(`return (${f})`);
        challenges.sort(getSort());
      }
    } catch (error) {
      // Ignore errors with theme challenge sorting
      console.log("Error running challenge_order function");
      console.log(error);
    }

    return challenges;
  },

  async loadChallenges() {
    this.challenges = await this.getBoardChallenges();
  },

  async loadChallenge(challengeId) {
    if (this.moduleId && !this.challenges.some(challenge => challenge.id === Number(challengeId))) {
      return;
    }
    const request = ++challengeRequest;
    releaseOwlPanel();

    // Challenge scripts share CTFd._internal.challenge, so load them serially.
    challengeLoad = challengeLoad.catch(() => {}).then(async () => {
      if (request !== challengeRequest) return;
      const data = await CTFd.pages.challenges.getChallenge(challengeId);
      if (request !== challengeRequest) return;
      CTFd._internal.challenge = {};
      const hooks = CTFd._functions.challenge;
      if (hooks.displayChallenge) hooks.displayChallenge(data);
      await CTFd.utils.ajax.getScript(
        CTFd.config.urlRoot + data.type_data.scripts.view,
      );
      if (request !== challengeRequest) return;
      const challenge = CTFd._internal.challenge;
      challenge.data = data;
      challenge.preRender();
      if (hooks.renderChallenge) {
        hooks.renderChallenge(challenge);
        challenge.postRender();
        return;
      }
      data.view = addTargetBlank(data.view);
      Alpine.store("challenge").data = data;
      await new Promise(resolve => Alpine.nextTick(resolve));
      if (request !== challengeRequest) return;
      Modal.getOrCreateInstance(
        document.getElementById("challenge-window"),
      ).show();
      history.replaceState(
        null,
        null,
        `#${encodeURIComponent(data.name)}-${challengeId}`,
      );
      challenge.postRender();
    });
    return challengeLoad;
  },
}));

Alpine.start();
