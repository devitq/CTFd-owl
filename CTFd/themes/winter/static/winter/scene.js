(function () {
    var canvas = document.querySelector(".winter-scene");
    var snow = document.querySelector(".winter-snow");
    var context = snow.getContext("2d");
    var scenery = canvas.getContext("2d");
    if (!context || !scenery)
        return;
    var motion = window.matchMedia
        ? window.matchMedia("(prefers-reduced-motion: reduce)")
        : { matches: false };
    var now = function () { return window.performance && window.performance.now
        ? window.performance.now()
        : Date.now(); };
    var requestFrame = function (callback) { return window.requestAnimationFrame
        ? window.requestAnimationFrame(callback)
        : window.setTimeout(function () { return callback(now()); }, 33); };
    var cancelFrame = function (id) {
        if (window.cancelAnimationFrame)
            window.cancelAnimationFrame(id);
        else
            window.clearTimeout(id);
    };
    var pixelSize = 3;
    var zoomQuery;
    var flakes = [];
    var chimneys = [];
    var launchSites = [];
    var villageWindows = [];
    var frame;
    var previousTime;
    var sceneryScale = 1;
    var animationWidth = 0;
    var animationHeight = 0;
    var levels = [
        { offset: 75, relief: 16, phase: 0.6, color: "#283c52", snow: "#354d63" },
        { offset: 56, relief: 13, phase: 2.4, color: "#40586d", snow: "#75899d" },
        { offset: 35, relief: 12, phase: 4.7, color: "#536e83", snow: "#9cb2c4" },
        { offset: 13, relief: 8, phase: 1.4, color: "#7893a8", snow: "#bed1df" },
    ];
    var mobileLevels = [
        { offset: 88, relief: 9, phase: 0.6, color: "#283c52", snow: "#354d63" },
        { offset: 62, relief: 8, phase: 2.4, color: "#40586d", snow: "#75899d" },
        { offset: 37, relief: 7, phase: 4.7, color: "#536e83", snow: "#9cb2c4" },
        { offset: 12, relief: 5, phase: 1.4, color: "#7893a8", snow: "#bed1df" }
    ];
    var foreground = levels[3];
    function slope(x, width, level) {
        var angle = x / width * Math.PI * 2;
        return Math.round(level.offset + level.relief *
            (0.7 * Math.sin(angle + level.phase) + 0.3 * Math.sin(2 * angle - level.phase)));
    }
    function drawScenery(cellSize, zoom, compactVillage) {
        var terrain = compactVillage ? mobileLevels : levels;
        foreground = terrain[3];
        var villageHeight = Math.ceil(canvas.height / cellSize);
        var villageWidth = Math.ceil(canvas.width / cellSize);
        scenery.clearRect(0, 0, canvas.width, canvas.height);
        scenery.setTransform(cellSize, 0, 0, cellSize, 0, canvas.height - villageHeight * cellSize);
        chimneys.length = 0;
        launchSites.length = 0;
        villageWindows.length = 0;
        function rect(color, x, y, w, h) {
            scenery.fillStyle = color;
            scenery.fillRect(x, y, w, h);
        }
        function hillside(level) {
            for (var x = 0; x < villageWidth; x++) {
                var y = villageHeight - slope(x, villageWidth, level);
                rect(level.color, x, y, 1, villageHeight - y);
                rect(level.snow, x, y, 1, 2);
            }
        }
        function windowLight(x, y, w, h, color, wall) {
            rect(color, x, y, w, h);
            villageWindows.push({
                x: x * cellSize * animationWidth / canvas.width,
                y: animationHeight + (y - villageHeight) * sceneryScale,
                width: w * cellSize * animationWidth / canvas.width,
                height: h * sceneryScale,
                position: x / villageWidth,
                color: color,
                shade: wall,
                lit: true,
                changeAt: villageTime + 6 + Math.random() * 38
            });
        }
        function house(x, y, size, wall, roof, distant, variant) {
            var half = Math.floor(size / 2);
            var left = x - half;
            var stories = variant === 2 ? 2 : 1;
            var top = y - Math.round(size * 0.55) - (stories - 1) * 4;
            var roofHeight = variant === 1 ? 3 : half;
            var snow = distant ? "#829aaf" : "#c5d5e0";
            rect(wall, left, top, size, y - top);
            rect("#2e394d", left + size - 2, top, 2, y - top);
            var chimneyX = x + half - 2;
            var chimneyY = top - roofHeight - 2;
            rect("#596475", chimneyX - 1, chimneyY, 2, roofHeight + 1);
            var smokeX = chimneyX * cellSize * animationWidth / canvas.width;
            var smokeY = animationHeight + (chimneyY - villageHeight) * sceneryScale;
            var nearbySmoke = chimneys.some(function (chimney) {
                return Math.abs(chimney.x - smokeX) < 30 * sceneryScale &&
                    Math.abs(chimney.y - smokeY) < 22 * sceneryScale;
            });
            if (!distant && !nearbySmoke && chimneys.length < 6 && x % 3 !== 0) {
                chimneys.push({ x: smokeX, y: smokeY });
            }
            for (var row = 0; row <= roofHeight; row++) {
                var run = variant === 1 ? half - 2 + row : row + 1;
                var roofY = top - roofHeight + row;
                rect(roof, x - run, roofY, run * 2 + 1, 1);
                rect(snow, x - run, roofY, Math.min(2, run * 2 + 1), 1);
                if (row === 0 && variant === 1)
                    rect(snow, x - run, roofY, run * 2 + 1, 1);
            }
            var windowColor = distant ? "#b89471" : "#ffca81";
            for (var story = 0; story < stories; story++) {
                var windowY = top + 2 + story * 4;
                for (var offset = 2; offset < size - 2; offset += 4) {
                    windowLight(left + offset, windowY, 2, 2, windowColor, "#394556");
                }
            }
            if (variant === 3) {
                rect(wall, left - 3, y - 4, 4, 4);
                rect(snow, left - 4, y - 5, 5, 1);
                rect("#30374a", left - 2, y - 3, 2, 3);
            }
            else if (!distant) {
                rect("#30374a", x, y - 3, 2, 3);
            }
        }
        function garden(x, y, size) {
            rect("#596b79", x, y, size, 6);
            for (var row = 1; row < 6; row += 2) {
                rect("#a9bdcc", x + row - 1, y + row, size - row + 1, 1);
            }
            rect("#49596b", x - 1, y + 6, size + 2, 1);
            for (var post = -1; post <= size; post += 3) {
                rect("#685e68", x + post, y + 4, 1, 4);
                rect("#c1d0da", x + post, y + 4, 1, 1);
            }
        }
        function shed(x, y, wall) {
            rect(wall, x, y - 5, 6, 5);
            rect("#384453", x + 2, y - 3, 2, 3);
            rect("#b5c9d7", x - 1, y - 6, 8, 1);
        }
        function school(x, y) {
            rect("#a58a76", x - 11, y - 11, 23, 11);
            rect("#c9d6de", x - 12, y - 13, 25, 2);
            rect("#6f5f67", x - 9, y - 15, 19, 2);
            rect("#b29b85", x - 3, y - 16, 7, 16);
            rect("#c9d6de", x - 4, y - 17, 9, 1);
            for (var _i = 0, _a = [-9, -6, 5, 8]; _i < _a.length; _i++) {
                var offset = _a[_i];
                windowLight(x + offset, y - 9, 2, 2, "#ffe0a2", "#665e64");
                rect("#c7a77e", x + offset, y - 5, 2, 2);
            }
            rect("#554f58", x - 1, y - 6, 3, 6);
            rect("#dce2e5", x - 3, y - 1, 7, 1);
        }
        function shop(x, y) {
            rect("#567e79", x - 8, y - 8, 17, 8);
            rect("#263e52", x - 9, y - 10, 19, 2);
            rect("#b9d1da", x - 8, y - 11, 17, 1);
            windowLight(x - 6, y - 5, 6, 3, "#ffd991", "#344e53");
            rect("#39545b", x + 3, y - 5, 3, 5);
            for (var stripe = 0; stripe < 7; stripe++) {
                var color = stripe % 2 ? "#c4d2d8" : "#b56261";
                rect(color, x - 7 + stripe * 2, y - 7, 2, 2);
            }
        }
        function barn(x, y) {
            rect("#815052", x - 8, y - 10, 17, 10);
            [3, 7, 11, 15, 17].forEach(function (span, row) {
                var left = x - Math.floor(span / 2);
                rect(row < 2 ? "#c0d0dc" : "#596b80", left, y - 15 + row, span, 1);
            });
            rect("#493d49", x - 4, y - 7, 9, 7);
            rect("#78545a", x, y - 7, 1, 7);
        }
        function relay(x, y) {
            for (var row = 0; row < 38; row++) {
                var half = 1 + Math.floor(row / 12);
                var color = Math.floor(row / 6) % 2 ? "#a5b7c8" : "#a26972";
                rect(color, x - half, y - 38 + row, 1, 1);
                rect(color, x + half, y - 38 + row, 1, 1);
                rect(color, x - half + row % (half * 2 + 1), y - 38 + row, 1, 1);
            }
            rect("#bccdda", x - 3, y - 36, 7, 1);
            rect("#bccdda", x - 2, y - 29, 5, 1);
            rect("#ff777d", x, y - 40, 1, 2);
        }
        function cabin(x, y) {
            house(x, y, 13, "#80604e", "#49485a", false, 3);
            for (var row = 2; row <= 6; row += 2) {
                rect("#98735c", x - 6, y - row, 4, 1);
            }
            rect("#b7c8d3", x - 11, y - 2, 4, 1);
            rect("#8b9fad", x - 12, y - 1, 6, 1);
        }
        function well(x, y) {
            rect("#5c6170", x - 2, y - 3, 5, 3);
            rect("#9aadb8", x - 2, y - 3, 5, 1);
            rect("#705d5b", x - 2, y - 7, 1, 4);
            rect("#705d5b", x + 2, y - 7, 1, 4);
            rect("#9bb3c1", x - 3, y - 8, 7, 1);
            rect("#c9d9e3", x - 2, y - 9, 5, 1);
        }
        function woodpile(x, y) {
            rect("#6d5149", x, y - 2, 8, 2);
            rect("#9a7359", x + 1, y - 4, 6, 2);
            rect("#c0d0dc", x + 1, y - 4, 6, 1);
            for (var log = 0; log < 8; log += 2)
                rect("#bc966e", x + log, y - 1, 1, 1);
        }
        function haystack(x, y) {
            rect("#8a765f", x - 3, y - 3, 7, 3);
            rect("#aa9272", x - 2, y - 4, 5, 1);
            rect("#c0d0dc", x - 1, y - 5, 3, 1);
        }
        function church(x, y) {
            rect("#624955", x - 10, y - 12, 21, 12);
            rect("#a27472", x - 10, y - 12, 16, 11);
            rect("#435e73", x - 12, y - 14, 24, 2);
            rect("#b5c9d7", x - 9, y - 15, 19, 1);
            rect("#8e6265", x - 5, y - 25, 11, 12);
            rect("#b58a82", x - 5, y - 25, 3, 11);
            rect("#405a70", x - 6, y - 26, 13, 2);
            rect("#779eb2", x - 4, y - 28, 9, 2);
            rect("#899ba5", x - 1, y - 33, 3, 5);
            [1, 3, 5, 5, 3].forEach(function (w, row) {
                rect("#729cae", x - Math.floor(w / 2), y - 38 + row, w, 1);
            });
            rect("#efca89", x, y - 44, 1, 6);
            rect("#efca89", x - 2, y - 42, 5, 1);
            rect("#f7b976", x, y - 22, 2, 4);
            rect("#ffce8b", x - 7, y - 9, 2, 4);
            rect("#ffce8b", x + 5, y - 9, 2, 4);
            rect("#433947", x - 1, y - 6, 3, 6);
        }
        function birch(x, y, size) {
            var top = y - size;
            rect("#78828c", x, top, 1, size);
            rect("#bbcbd5", x - 1, top + 2, 1, size - 2);
            for (var branch = 0; branch < 3; branch++) {
                var side = branch % 2 ? 1 : -1;
                var start = top + 3 + branch * 2;
                for (var step = 1; step <= 3; step++) {
                    rect("#8796a2", x + side * step, start - step, 1, 1);
                }
                rect("#4f5c69", x - 1, start + 1, 1, 1);
            }
        }
        function spruce(x, y, size, decorated) {
            if (decorated === void 0) { decorated = false; }
            rect("#66595d", x, y - 4, 1, 4);
            for (var row = 0; row < size; row++) {
                var tier = Math.floor(row / 4);
                var half = tier + Math.floor((row % 4) / 2);
                var left = x - half;
                var top_1 = y - size - 2 + row;
                rect("#2c4e50", left, top_1, half * 2 + 1, 1);
                if (row % 4 < 2) {
                    rect("#9db7c2", left, top_1, Math.max(1, half), 1);
                }
            }
            if (decorated) {
                var tip = y - size - 2;
                rect("#ffe2a1", x, tip - 2, 1, 2);
                rect("#ffe2a1", x - 1, tip - 1, 3, 1);
                var lights = ["#ff9094", "#ffd481", "#99ddd9", "#ffe4ab"];
                for (var row = 3; row < size; row += 2) {
                    var half = Math.floor(row / 4) + Math.floor((row % 4) / 2);
                    var side = row % 4 === 1 ? -1 : 1;
                    rect(lights[((row - 3) / 2) % lights.length], x + side * Math.min(half, 2), tip + row, 1, 1);
                }
            }
        }
        function shrub(x, y, width) {
            rect("#475f65", x - 1, y - 2, width + 2, 2);
            rect("#566e71", x, y - 3, width, 1);
            rect("#a9becb", x + 1, y - 4, width - 2, 1);
        }
        var streets = [
            [0.04, 0.11, 0.20, 0.35, 0.42, 0.55, 0.76, 0.84, 0.93],
            [0.07, 0.16, 0.41, 0.53, 0.61, 0.76, 0.87, 0.96],
            [0.04, 0.16, 0.23, 0.33, 0.56, 0.65, 0.75, 0.90],
        ];
        var compactLots = [
            [0, 3, 5, 7],
            [0, 2, 5, 7],
            [1, 3, 5, 7]
        ];
        var walls = ["#80646a", "#526074", "#8a756b", "#5a677b"];
        var roofs = ["#5d485a", "#344d63", "#6d515b", "#3b596c"];
        streets.forEach(function (street, tier) {
            var level = terrain[tier];
            hillside(level);
            var ground = function (x) { return villageHeight - slope(x, villageWidth, level) + 1; };
            [0.24 + tier * 0.06, 0.67 + tier * 0.05].forEach(function (position) {
                var x = Math.round(position * villageWidth);
                launchSites.push({
                    x: x * cellSize / canvas.width,
                    y: 1 + (ground(x) - villageHeight - 1) * cellSize / canvas.height
                });
            });
            street.forEach(function (position, index) {
                if (compactVillage && compactLots[tier].indexOf(index) === -1) return;
                if (compactVillage && tier === 1 && index === 2) position = 0.47;
                if (compactVillage && tier === 1 && index === 7) position = 0.93;
                var _a;
                var x = Math.round(position * villageWidth);
                var palette = (index + tier) % walls.length;
                var size = 6 + tier * 2 + (index * 7 % 5);
                var variant = (index * 3 + tier) % 4;
                var y = ground(x);
                var nextX = Math.round(((_a = street[index + 1]) !== null && _a !== void 0 ? _a : 1) * villageWidth);
                var gap = nextX - x;
                var landmarks = tier === 0 ? { 7: relay } : { 2: school, 5: shop };
                var building = tier === 2 ? { 1: barn, 3: cabin }[index] : landmarks[index];
                if (building) {
                    building(x, y);
                    return;
                }
                var visibleAtZoom = compactVillage || zoom >= 0.85 ||
                    (zoom >= 0.65 ? index % 3 !== 1 : index % 2 === 0);
                if (visibleAtZoom)
                    house(x, y, size, walls[palette], roofs[palette], tier === 0, variant);
                var yardX = x + Math.ceil(size / 2) + 2;
                var nearLandmark = tier === 1 && Math.abs(yardX - villageWidth * 0.29) < 14;
                if (nearLandmark || gap < 18)
                    return;
                if (!compactVillage && zoom >= 0.98 && (tier === 0 || (gap >= 26 && index % 2 === 0))) {
                    var neighbor = Math.round(x + gap / 2);
                    var neighborColor = (palette + 1) % walls.length;
                    house(neighbor, ground(neighbor) + 3, 7 + tier, walls[neighborColor], roofs[neighborColor], tier === 0, (variant + 1) % 4);
                }
                else if (tier === 0) {
                    return;
                }
                else if (index % 3 === 0) {
                    shed(yardX, ground(yardX) + 3, walls[palette]);
                }
                else {
                    garden(yardX, ground(yardX) + 3, Math.min(16, gap - 12));
                }
            });
            if (tier === 1) {
                [0.24, 0.34, 0.48, 0.67, 0.81, 0.94].forEach(function (position, index) {
                    var x = Math.round(villageWidth * position);
                    spruce(x, ground(x), 9 + x % 4, index === 1 || index === 3);
                });
            }
            if (tier === 0) {
                for (var _i = 0, _a = [0.26, 0.28, 0.63, 0.89]; _i < _a.length; _i++) {
                    var position = _a[_i];
                    var x = Math.round(villageWidth * position);
                    birch(x, ground(x), 9 + x % 4);
                }
            }
            if (tier === 1) {
                var x = Math.round(villageWidth * 0.29);
                church(x, ground(x));
            }
        });
        var front = foreground;
        hillside(front);
        for (var x = 0; x < villageWidth; x++) {
            var path = Math.round(8 + 4 * Math.sin(x / villageWidth * 7 + 1.8));
            var y = villageHeight - slope(x, villageWidth, front) + path;
            rect("#617e96", x, y, 1, 1);
            if (x % 9 === 0) {
                rect("#a4bccc", x, y + 3 + (x * 7 % 8), 3 + (x % 4), 1);
            }
        }
        [0.09, 0.36, 0.59, 0.84].forEach(function (position, index) {
            var x = Math.round(villageWidth * position);
            var y = villageHeight - slope(x, villageWidth, front) + 3;
            garden(x, y, index % 2 ? 10 : 14);
            if (index === 0)
                shed(x - 7, y + 3, walls[index]);
            if (index === 1)
                well(x - 6, y + 4);
            if (index === 2)
                woodpile(x - 10, y + 5);
            if (index === 3) {
                haystack(x - 9, y + 3);
                haystack(x - 17, y + 6);
            }
        });
        [0.04, 0.22, 0.49, 0.68, 0.95].forEach(function (position, index) {
            var x = Math.round(villageWidth * position);
            var y = villageHeight - slope(x, villageWidth, front) + 2;
            if (index % 2 === 0)
                birch(x, y, 11 + index);
            shrub(x + 4, y + 2, 5 + index % 3);
            shrub(x - 7, y + 4, 4);
        });
        [0.06, 0.13, 0.32, 0.44, 0.65, 0.78, 0.91].forEach(function (position, index) {
            var x = Math.round(villageWidth * position);
            var y = villageHeight - slope(x, villageWidth, front) + 4;
            spruce(x, y, 10 + index % 3 * 2, index === 2 || index === 5);
            if (index % 2 === 0)
                spruce(x + 6, y + 2, 7);
        });
        scenery.setTransform(1, 0, 0, 1, 0, 0);
    }
    function makeFlake(width, height, scattered) {
        var depth = Math.random();
        var layer = depth < 0.5 ? 0 : depth < 0.84 ? 1 : 2;
        return {
            x: Math.random() * width,
            y: scattered ? Math.random() * height : -2 - Math.random() * 12,
            speed: 5 + 5 * layer + Math.random() * 4,
            opacity: [0.35, 0.68, 0.94][layer],
            size: layer === 2 ? 2 : 1,
            cross: layer === 2 && Math.random() < 0.3,
            phase: Math.random() * Math.PI * 2,
        };
    }
    var bursts = [];
    var showTime = 0;
    var nextVolley = 0;
    var launchIndex = 0;
    var fireworkColors = ["#ffda92", "#ffa0aa", "#a4e7e4", "#c5b7ff", "#9acbff"];

    function launchFirework(site, delay, pattern) {
        var sparks = [];
        var count = pattern === 3 ? 27 : 36;
        for (var index = 0; index < count; index++) {
            var angle = index * Math.PI * 2 / count;
            var speed = 16 + Math.random() * 12;
            if (pattern === 0) speed = 22;
            if (pattern === 1) speed = index % 2 ? 11 : 24;
            if (pattern === 3) angle = Math.PI + index * Math.PI / (count - 1);
            sparks.push({
                x: Math.cos(angle) * speed,
                y: Math.sin(angle) * speed * (pattern === 2 ? 0.62 : 1),
                glint: Math.random() * Math.PI * 2
            });
        }
        var color = Math.floor(Math.random() * fireworkColors.length);
        return {
            time: showTime + delay,
            from: site,
            x: site.x + (Math.random() - 0.5) * 0.15,
            y: 0.13 + Math.random() * 0.26,
            flight: 0.6 + Math.random() * 0.6,
            life: pattern === 2 ? 2.4 : 1.65,
            gravity: pattern === 2 ? 14 : 7,
            color: fireworkColors[color],
            accent: fireworkColors[(color + 2) % fireworkColors.length],
            sparks: sparks
        };
    }

    function drawFireworks(dt, width, height) {
        if (!newYearCelebration) return;
        showTime += dt;
        if (showTime >= nextVolley && launchSites.length) {
            var count = Math.min(launchSites.length, 2 + Math.floor(Math.random() * 3));
            var pattern = Math.floor(Math.random() * 4);
            for (var shot = 0; shot < count; shot++) {
                var site = launchSites[(launchIndex + shot) % launchSites.length];
                bursts.push(launchFirework(site, shot * Math.random() * 0.16, (pattern + shot) % 4));
            }
            launchIndex = (launchIndex + count + 1) % launchSites.length;
            nextVolley = showTime + 1.1 + Math.random() * 1.3;
        }

        for (var i = bursts.length - 1; i >= 0; i--) {
            var burst = bursts[i];
            var elapsed = showTime - burst.time;
            if (elapsed < 0) continue;
            var age = elapsed - burst.flight;
            if (age < 0) {
                context.fillStyle = burst.color;
                for (var trail = 0; trail < 6; trail++) {
                    var progress = (elapsed - trail * 0.024) / burst.flight;
                    if (progress < 0) continue;
                    var launchX = burst.from.x + (burst.x - burst.from.x) * progress;
                    var launchY = burst.from.y + (burst.y - burst.from.y) * progress;
                    context.globalAlpha = 0.88 * (1 - trail / 6);
                    context.fillRect(Math.round(launchX * width), Math.round(launchY * height), 1, 2);
                }
                continue;
            }
            if (age >= burst.life) {
                bursts.splice(i, 1);
                continue;
            }

            var expansion = age / (1 + age * 0.45);
            for (var j = 0; j < burst.sparks.length; j++) {
                var spark = burst.sparks[j];
                var x = burst.x * width + spark.x * expansion;
                var y = burst.y * height + spark.y * expansion + burst.gravity * age * age;
                context.fillStyle = j % 3 ? burst.color : burst.accent;
                context.globalAlpha = (1 - age / burst.life) *
                    (0.52 + 0.32 * Math.sin(spark.glint + age * 13));
                context.fillRect(Math.round(x), Math.round(y), j % 5 === 0 ? 2 : 1, 1);
            }
        }
        context.globalAlpha = 1;
    }

    var villageTime = 0;
    function drawWindowLights(dt, height) {
        villageTime += dt;
        villageWindows.forEach(function (light) {
            if (villageTime >= light.changeAt) {
                light.lit = !light.lit;
                light.changeAt = villageTime + 7 + Math.random() * 28;
            }
            // Foreground hills can cover windows on the lower edge of a distant terrace.
            if (light.y + light.height > height - sceneryScale * slope(
                light.position, 1, foreground
            )) return;
            if (light.lit) return;
            context.fillStyle = light.shade;
            context.fillRect(light.x, light.y, light.width, light.height);
        });
    }

    function draw(time) {
        var dt = previousTime === undefined ? 0 : Math.min((time - previousTime) / 1000, 0.05);
        previousTime = time;
        var width = animationWidth, height = animationHeight;
        context.clearRect(0, 0, width, height);
        if (!motion.matches) drawWindowLights(dt, height);
        if (!motion.matches) {
            context.fillStyle = "#a9bacc";
            chimneys.forEach(function (_a, index) {
                var x = _a.x, y = _a.y;
                for (var puff = 0; puff < 4; puff++) {
                    var age = (time / 4700 + index * 0.37 + puff / 4) % 1;
                    var size = 1.5 + age * 3;
                    context.globalAlpha = Math.sin(age * Math.PI) * 0.27;
                    var left = x + age * age * 11;
                    var top_2 = y - age * 17;
                    context.fillRect(left, top_2, size, size * 0.55);
                    context.fillRect(left + size * 0.2, top_2 - size * 0.25, size * 0.6, size);
                }
            });
        }
        context.globalAlpha = 1;
        context.fillStyle = "#e7f2ff";
        for (var index = 0; index < flakes.length; index++) {
            var flake = flakes[index];
            flake.x = (flake.x + (Math.sin(time / 1600 + flake.phase) * 5 + 2) * dt + width) % width;
            flake.y += flake.speed * dt;
            var x = flake.x;
            if (flake.y >= height - sceneryScale * slope(x / sceneryScale, width / sceneryScale, foreground)) {
                flakes[index] = makeFlake(width, height, false);
                continue;
            }
            var y = flake.y;
            context.globalAlpha = flake.opacity;
            if (flake.cross) {
                context.fillRect(x - 1, y, 3, 1);
                context.fillRect(x, y - 1, 1, 3);
            }
            else {
                context.fillRect(x, y, flake.size, flake.size);
            }
        }
        context.globalAlpha = 1;
        if (!motion.matches) {
            drawFireworks(dt, width, height);
            frame = requestFrame(draw);
        }
    }
    function resize() {
        if (frame !== undefined)
            cancelFrame(frame);
        previousTime = undefined;
        if (!canvas.clientWidth || !canvas.clientHeight)
            return;
        var deviceScale = window.devicePixelRatio || 1;
        var compactVillage = canvas.clientWidth < 600;
        var largeScreen = canvas.clientWidth >= 1100 && canvas.clientHeight >= 650;
        var scenePixel = Math.max(pixelSize * (largeScreen ? 1.2 : 1), pixelSize / deviceScale);
        var width = Math.ceil(canvas.clientWidth / scenePixel);
        var height = Math.ceil(canvas.clientHeight / scenePixel);
        animationWidth = width;
        animationHeight = height;
        var bounds = canvas.getBoundingClientRect();
        var renderScale = Math.min(deviceScale, 4096 / Math.max(bounds.width, bounds.height),
            Math.sqrt(3200000 / (bounds.width * bounds.height)));
        canvas.width = Math.max(1, Math.floor(bounds.width * renderScale));
        canvas.height = Math.max(1, Math.floor(bounds.height * renderScale));
        var cellSize = Math.max(1, Math.min(
            Math.round(scenePixel * renderScale),
            Math.floor(canvas.width / (compactVillage ? 140 : 180)),
            Math.floor(canvas.height / (largeScreen ? 180 : 215))
        ));
        sceneryScale = cellSize * animationHeight / canvas.height;
        var dpr = Math.min(renderScale, 2);
        snow.width = Math.max(1, Math.floor(snow.clientWidth * dpr));
        snow.height = Math.max(1, Math.floor(snow.clientHeight * dpr));
        context.setTransform(snow.width / width, 0, 0, snow.height / height, 0, 0);
        var zoom = window.outerWidth && window.innerWidth
            ? window.outerWidth / window.innerWidth
            : 1;
        drawScenery(cellSize, zoom, compactVillage);
        var count = Math.max(32, Math.min(290, Math.round(width * height / 550)));
        flakes = [];
        if (!motion.matches) {
            for (var index = 0; index < count; index++) {
                flakes.push(makeFlake(width, height, true));
            }
        }
        draw(now());
    }
    function watchZoom() {
        if (window.matchMedia) {
            if (zoomQuery) {
                if (zoomQuery.removeEventListener)
                    zoomQuery.removeEventListener("change", watchZoom);
                else if (zoomQuery.removeListener)
                    zoomQuery.removeListener(watchZoom);
            }
            zoomQuery = window.matchMedia("(resolution: ".concat(window.devicePixelRatio || 1, "dppx)"));
            if (zoomQuery.addEventListener)
                zoomQuery.addEventListener("change", watchZoom);
            else if (zoomQuery.addListener)
                zoomQuery.addListener(watchZoom);
        }
        resize();
    }
    window.addEventListener("resize", resize);
    if (motion.addEventListener)
        motion.addEventListener("change", resize);
    else if (motion.addListener)
        motion.addListener(resize);
    watchZoom();
})();
