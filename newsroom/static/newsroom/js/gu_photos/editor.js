// The photo editing screen of the picker. The preview repeats the sums in
// newsroom/photo_edits.py, so change both together.
(function () {
    'use strict';

    if (window.GUPhotoEditor) {
        return;
    }

    var SHAPES = [['Any shape', 0], ['3:2', 3 / 2], ['16:9', 16 / 9], ['Square', 1], ['4:5', 4 / 5]];
    var SIDES = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'];
    var LIGHT = [
        ['brightness', 'Brightness', -100], ['contrast', 'Contrast', -100], ['shadows', 'Lift shadows', 0],
        ['warmth', 'Warmth', -100], ['sharpness', 'Sharpness', 0]
    ];
    // The last blue is half as strong as on the site, or black text under it is unreadable
    var COLORS = [
        ['Yellow', '#ffeb3b'], ['Green', '#8ee68e'], ['Blue', '#8ecbff'], ['Pink', '#ff9ec7'], ['Orange', '#ffa552'],
        ['GroundUp cyan', '#00b1f0'], ['GroundUp yellow', '#f7c600'], ['GroundUp blue', '#81a8dd']
    ];
    var marker = { color: COLORS[0][1], own: '', size: 6, straight: false }; // kept for the next photo
    var MIN_SIDE = 100; // pixels, same as the server
    var PREVIEW = 1600;

    function blank() {
        return {
            turn: 0, angle: 0, areas: [], marks: [], ratio: 0, crop: { x: 0, y: 0, w: 1, h: 1 },
            light: { brightness: 0, contrast: 0, shadows: 0, warmth: 0, sharpness: 0 }
        };
    }

    function copy(data) {
        return JSON.parse(JSON.stringify(data));
    }

    function whole(crop) {
        return crop.w > 0.999 && crop.h > 0.999;
    }

    function within(n, low, high) {
        return Math.max(low, Math.min(high, n));
    }

    // Boxes are {x, y, w, h}, fractions of the photo. ratio is width / height
    // in the same fractions, or 0 for any shape.

    function resized(from, side, dx, dy, ratio, min) {
        var left = from.x, top = from.y, right = from.x + from.w, bottom = from.y + from.h;
        if (/w/.test(side)) { left = within(left + dx, 0, right - min); }
        if (/e/.test(side)) { right = within(right + dx, left + min, 1); }
        if (/n/.test(side)) { top = within(top + dy, 0, bottom - min); }
        if (/s/.test(side)) { bottom = within(bottom + dy, top + min, 1); }
        var w = right - left, height = bottom - top;
        if (ratio) {
            var roomX = /w/.test(side) ? right : 1 - left;
            var roomY = /n/.test(side) ? bottom : 1 - top;
            w = side === 'n' || side === 's' ? height * ratio
                : side.length === 1 ? w : Math.max(w, height * ratio);
            w = Math.min(w, roomX, roomY * ratio);
            height = w / ratio;
            if (/w/.test(side)) { left = right - w; }
            if (/n/.test(side)) { top = bottom - height; }
        }
        return { x: left, y: top, w: w, h: height };
    }

    function moved(from, dx, dy) {
        return {
            x: within(from.x + dx, 0, 1 - from.w), y: within(from.y + dy, 0, 1 - from.h), w: from.w, h: from.h
        };
    }

    function turnedBox(box) {
        return { x: within(1 - box.y - box.h, 0, 1), y: box.x, w: box.h, h: box.w };
    }

    function turnedPoint(point) {
        return [1 - point[1], point[0]];
    }

    function put(el, box) {
        el.style.left = box.x * 100 + '%';
        el.style.top = box.y * 100 + '%';
        el.style.width = box.w * 100 + '%';
        el.style.height = box.h * 100 + '%';
    }

    function curve(light, warm) {
        var table = [];
        for (var level = 0; level < 256; level++) {
            var v = Math.pow(level / 255, Math.pow(2, -light.brightness));
            v += light.shadows * 1.8 * v * Math.pow(1 - v, 3);
            v = (v - 0.5) * (1 + light.contrast / 2) + 0.5;
            table.push(within(v * (1 + warm * light.warmth * 0.15), 0, 1).toFixed(4));
        }
        return table.join(' ');
    }

    // Goes part of the way to the full range from dark to light
    function automatic(canvas) {
        var small = document.createElement('canvas');
        small.width = small.height = 200;
        var context = small.getContext('2d');
        context.drawImage(canvas, 0, 0, 200, 200);
        var data = context.getImageData(0, 0, 200, 200).data, levels = [];
        for (var i = 0; i < data.length; i += 4) {
            levels.push((0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2]) / 255);
        }
        levels.sort(function (a, b) { return a - b; });
        function at(part) { return within(levels[Math.floor(part * (levels.length - 1))], 0.004, 0.996); }
        var low = at(0.01), high = at(0.99), middle = (at(0.5) + (low + high) / 2) / 2;
        // -log2 of the power that takes the middle to just under half
        var brightness = -Math.log(Math.log(0.47) / Math.log(middle)) / Math.LN2;
        brightness = within(brightness * (brightness > 0 ? 0.7 : 0.35), -0.2, 0.5);
        var power = Math.pow(2, -brightness);
        var range = Math.pow(high, power) - Math.pow(low, power);
        return {
            brightness: Math.round(brightness * 100) / 100,
            contrast: Math.round(within(0.96 / range - 1, 0, 0.35) * 100) / 100
        };
    }

    // In steps, because browsers skip most pixels when shrinking a lot at once
    function shrunk(source, x, y, w, height, toW, toH) {
        do {
            var next = document.createElement('canvas');
            next.width = Math.max(toW, Math.ceil(w / 2));
            next.height = Math.max(toH, Math.ceil(height / 2));
            var context = next.getContext('2d');
            context.imageSmoothingQuality = 'high';
            context.drawImage(source, x, y, w, height, 0, 0, next.width, next.height);
            source = next;
            x = y = 0;
            w = next.width;
            height = next.height;
        } while (w > toW || height > toH);
        return source;
    }

    // Text under a dark marker would be unreadable
    function lightened(color) {
        var parts = [1, 3, 5].map(function (at) { return parseInt(color.slice(at, at + 2), 16); });
        var level = 0.299 * parts[0] + 0.587 * parts[1] + 0.114 * parts[2];
        var white = level < 130 ? (130 - level) / (255 - level) : 0;
        return '#' + parts.map(function (part) {
            return Math.round(part + (255 - part) * white).toString(16).padStart(2, '0');
        }).join('');
    }

    function Editor(holder, kit, options) {
        var h = kit.h;
        var edits = Object.assign(blank(), copy(options.edits || {}));
        var tool = 'crop';
        var selected = null; // one of edits.areas
        var comparing = false, saving = false, loaded = false, retried = false, before = '', failed = '';
        var photo = options.photo;
        var img = new Image();
        var plainCanvas = document.createElement('canvas'); // turned and straightened, nothing hidden
        var ui = {};

        function handles(el) {
            SIDES.forEach(function (side) {
                el.append(h('span', { 'class': 'handle ' + side, 'data-side': side }));
            });
            return el;
        }

        function build() {
            ui.canvas = h('canvas');
            ui.areas = h('div', { 'class': 'areas', tabindex: '-1' });
            ui.layer = h('div', { 'class': 'layer' }, ui.canvas, ui.areas);
            ui.shade = h('div', { 'class': 'shade' });
            ui.window = h('div', { 'class': 'window' }, ui.layer, ui.shade);
            ui.box = handles(h('div', {
                'class': 'box', tabindex: '0', role: 'group',
                'aria-label': 'Crop area. Arrow keys move it, shift and arrow keys resize it.'
            }));
            ui.frame = h('div', { 'class': 'crop-area' }, ui.window, ui.box);
            ui.photo = h('div', { 'class': 'photo' }, ui.frame);

            ui.tabs = {};
            var tabs = ui.tools = h('div', { 'class': 'shapes', role: 'group', 'aria-label': 'Tools' });
            [['crop', 'Crop'], ['blur', 'Blur'], ['cover', 'Redact'], ['highlight', 'Highlight'], ['light', 'Light']].forEach(function (item) {
                ui.tabs[item[0]] = h('button', {
                    type: 'button', 'class': 'tab', text: item[1], onclick: function () { choose(item[0]); }
                });
                tabs.append(ui.tabs[item[0]]);
            });
            ui.compare = h('button', { type: 'button', 'class': 'plain', text: 'Show original', onclick: function () {
                comparing = !comparing;
                paint();
            } });
            ui.reset = h('button', { type: 'button', 'class': 'plain', text: 'Reset', title: 'Undo all changes to this photo', onclick: function () {
                edits = blank();
                selected = null;
                redraw();
                choose(tool);
            } });
            ui.undo = h('button', { type: 'button', 'class': 'plain', text: 'Undo', title: 'Remove the last highlight', onclick: undoMark });
            tabs.append(h('span', { 'class': 'tab-end' }, ui.undo, ui.compare, ui.reset));

            ui.options = h('div', { 'class': 'options' });
            ui.status = h('span', { 'class': 'grow', role: 'status' });
            ui.save = h('button', { type: 'button', 'class': 'button primary', onclick: save });
            ui.filter = h('div', { hidden: true });
            holder.textContent = '';
            holder.append(tabs, ui.options, ui.photo, h('div', { 'class': 'bar' }, ui.status,
                h('button', { type: 'button', 'class': 'button', text: 'Cancel', onclick: options.onCancel }), ui.save), ui.filter);

            ui.box.addEventListener('pointerdown', dragCrop);
            ui.box.addEventListener('keydown', function (e) {
                nudge(e, edits.crop, cropRatio(), function (box) { edits.crop = box; });
            });
            ui.areas.addEventListener('pointerdown', dragArea);
            [ui.tools, ui.options, ui.areas].forEach(function (el) {
                el.addEventListener('keydown', function (e) {
                    if (tool === 'highlight' && e.key.toLowerCase() === 'z' && (e.metaKey || e.ctrlKey) && !e.shiftKey) {
                        e.preventDefault();
                        undoMark();
                    }
                });
            });
        }

        function choose(name) {
            tool = name;
            comparing = false;
            if (name !== 'blur' && name !== 'cover') {
                selected = null;
            }
            Object.keys(ui.tabs).forEach(function (key) { ui.tabs[key].setAttribute('aria-pressed', String(key === name)); });
            ui.options.textContent = '';
            ui.options.className = 'options for-' + name;
            ({ crop: cropOptions, blur: areaOptions, cover: areaOptions, highlight: highlightOptions, light: lightOptions })[name]();
            paint();
        }

        function slider(label, value, low, high, step, unit, change) {
            var output = h('output', { text: value + unit });
            var input = h('input', { type: 'range', min: low, max: high, step: step });
            input.value = value;
            input.addEventListener('input', function () {
                output.textContent = input.value + unit;
                comparing = false;
                change(+input.value);
                paint();
            });
            return h('label', { 'class': 'slider' }, h('span', {}, h('span', { text: label }), output), input);
        }

        function cropOptions() {
            var shapes = h('div', { 'class': 'choices', role: 'group', 'aria-label': 'Shape' });
            SHAPES.forEach(function (shape) {
                shapes.append(h('button', {
                    type: 'button', 'class': 'choice', text: shape[0], 'aria-pressed': String(shape[1] === edits.ratio),
                    onclick: function () {
                        setShape(shape[1]);
                        choose('crop');
                    }
                }));
            });
            ui.options.append(shapes,
                h('button', { type: 'button', 'class': 'button small', onclick: turn }, kit.icon('turn'), 'Turn'),
                slider('Straighten', edits.angle, -10, 10, 0.5, '°', function (value) {
                    edits.angle = value;
                    edits.areas.forEach(follow);
                    edits.marks.forEach(followMark);
                    redraw();
                    ui.box.classList.add('lines');
                }));
        }

        function highlightOptions() {
            var colors = h('div', { 'class': 'swatches', role: 'group', 'aria-label': 'Colour' });
            var own = h('input', { type: 'color', 'aria-label': 'Choose another colour' });
            var ownSwatch = h('label', { 'class': 'swatch own', title: 'Choose another colour' }, own);
            function pick(color) {
                marker.color = color;
                colors.querySelectorAll('button').forEach(function (button) {
                    button.setAttribute('aria-pressed', String(button.dataset.color === color));
                });
                ownSwatch.classList.toggle('chosen', color === marker.own);
                ownSwatch.style.setProperty('--own', marker.own || 'transparent');
            }
            COLORS.forEach(function (item) {
                var button = h('button', {
                    type: 'button', 'class': 'swatch', title: item[0], 'aria-label': item[0], 'data-color': item[1],
                    onclick: function () { pick(item[1]); }
                });
                button.style.backgroundColor = item[1];
                colors.append(button);
            });
            function chooseOwn() {
                marker.own = lightened(own.value);
                pick(marker.own);
            }
            own.addEventListener('input', chooseOwn);
            own.addEventListener('click', function () {
                own.value = marker.own || marker.color;
                if (marker.own) {
                    pick(marker.own);
                }
            });
            colors.append(ownSwatch);
            pick(marker.color);

            var lines = h('div', { 'class': 'choices', role: 'group', 'aria-label': 'Line' });
            [['Freehand', false], ['Straight', true]].forEach(function (item) {
                lines.append(h('button', {
                    type: 'button', 'class': 'choice', text: item[0], 'aria-pressed': String(item[1] === marker.straight),
                    title: item[1] ? 'You can also hold Shift' : null, onclick: function () {
                        marker.straight = item[1];
                        choose('highlight');
                    }
                }));
            });
            ui.options.append(lines, colors, slider('Thickness', marker.size, 1, 20, 1, '', function (value) {
                marker.size = value;
            }));
        }

        function undoMark() {
            edits.marks.pop();
            comparing = false;
            paint();
        }

        function areaOptions() {
            var kind = tool;
            ui.options.append(
                h('p', { text: kind === 'blur'
                    ? 'Drag over a face to blur it. Use Redact for names, numbers and signs.'
                    : 'Drag over anything you want to black out.' }),
                h('button', { type: 'button', 'class': 'button small', text: kind === 'blur' ? 'Add a blur' : 'Add a black box', onclick: function () {
                    selected = { kind: kind, x: 0.4, y: 0.4, w: 0.2, h: 0.2 };
                    drawn(selected);
                    edits.areas.push(selected);
                    comparing = false;
                    paint();
                    focusArea();
                } }));
        }

        function lightOptions() {
            LIGHT.forEach(function (item) {
                ui.options.append(slider(item[1], Math.round(edits.light[item[0]] * 100), item[2], 100, 1, '', function (value) {
                    edits.light[item[0]] = value / 100;
                }));
            });
            ui.options.append(h('button', {
                type: 'button', 'class': 'button small', text: 'Auto', title: 'Adjust brightness and contrast automatically',
                onclick: function () {
                    Object.assign(edits.light, automatic(plainCanvas));
                    choose('light');
                }
            }));
        }

        function size() {
            return edits.turn % 180 ? { w: photo.height, h: photo.width } : { w: photo.width, h: photo.height };
        }

        function cropRatio() {
            return edits.ratio * size().h / size().w;
        }

        function setShape(ratio) {
            edits.ratio = ratio;
            var r = cropRatio();
            var w = ratio ? Math.min(1, r) : 1, height = ratio ? w / r : 1;
            edits.crop = { x: (1 - w) / 2, y: (1 - height) / 2, w: w, h: height };
        }

        function turn() {
            edits.turn = (edits.turn + 90) % 360;
            edits.crop = turnedBox(edits.crop);
            edits.ratio = 0;
            edits.areas.forEach(function (area) {
                Object.assign(area, turnedBox(area));
                Object.assign(area.drawn, turnedBox(area.drawn));
            });
            edits.marks.forEach(function (mark) {
                mark.points = mark.points.map(turnedPoint);
                mark.drawn.points = mark.drawn.points.map(turnedPoint);
            });
            redraw();
            choose('crop');
        }

        function redraw() {
            var scale = Math.min(1, PREVIEW / Math.max(img.naturalWidth, img.naturalHeight));
            var w = Math.round(img.naturalWidth * scale), height = Math.round(img.naturalHeight * scale);
            var sideways = edits.turn % 180;
            plainCanvas.width = ui.canvas.width = sideways ? height : w;
            plainCanvas.height = ui.canvas.height = sideways ? w : height;
            var context = plainCanvas.getContext('2d');
            context.translate(plainCanvas.width / 2, plainCanvas.height / 2);
            context.rotate((edits.turn + edits.angle) * Math.PI / 180);
            context.scale(zoom(edits.angle), zoom(edits.angle));
            context.drawImage(img, -w / 2, -height / 2, w, height);
            fit();
        }

        function drawOriginal(context) {
            var sideways = edits.turn % 180, w = ui.canvas.width, height = ui.canvas.height;
            context.save();
            context.translate(w / 2, height / 2);
            context.rotate(edits.turn * Math.PI / 180);
            context.drawImage(img, (sideways ? -height : -w) / 2, (sideways ? -w : -height) / 2, sideways ? height : w, sideways ? w : height);
            context.restore();
        }

        function fit() {
            if (!loaded) {
                return;
            }
            var style = getComputedStyle(ui.photo);
            var scale = Math.min(2,
                (ui.photo.clientWidth - parseFloat(style.paddingLeft) * 2) / ui.canvas.width,
                (ui.photo.clientHeight - parseFloat(style.paddingTop) * 2) / ui.canvas.height);
            ui.window.style.width = Math.max(40, Math.floor(ui.canvas.width * scale)) + 'px';
            ui.window.style.height = Math.max(40, Math.floor(ui.canvas.height * scale)) + 'px';
            paintLight();
        }

        function drawAreas(context) {
            edits.areas.forEach(function (area) {
                var x = Math.floor(area.x * ui.canvas.width), y = Math.floor(area.y * ui.canvas.height);
                var w = Math.ceil(area.w * ui.canvas.width), height = Math.ceil(area.h * ui.canvas.height);
                if (w < 1 || height < 1) {
                    return;
                }
                if (area.kind === 'cover') {
                    context.fillStyle = '#000';
                    context.fillRect(x, y, w, height);
                    return;
                }
                var block = Math.max(w, height) / 3;
                var small = shrunk(plainCanvas, x, y, w, height,
                    Math.max(1, Math.round(w / block)), Math.max(1, Math.round(height / block)));
                context.imageSmoothingQuality = 'high';
                context.drawImage(small, 0, 0, small.width, small.height, x, y, w, height);
            });
        }

        function drawMarks(context) {
            var w = ui.canvas.width, height = ui.canvas.height;
            edits.marks.forEach(function (mark) {
                context.save();
                context.globalCompositeOperation = 'multiply';
                context.strokeStyle = mark.color;
                context.lineWidth = mark.size * Math.max(w, height);
                context.lineCap = context.lineJoin = 'round';
                context.beginPath();
                mark.points.forEach(function (point) { context.lineTo(point[0] * w, point[1] * height); });
                context.stroke();
                context.restore();
            });
        }

        // How much to zoom in so that straightening leaves no empty corners
        function zoom(angle) {
            var a = Math.abs(angle) * Math.PI / 180, s = size();
            return Math.cos(a) + Math.max(s.w / s.h, s.h / s.w) * Math.sin(a);
        }

        function paintLight() {
            var light = edits.light;
            var on = !comparing && Object.keys(light).some(function (key) { return light[key]; });
            if (on) {
                var blur = (ui.window.clientWidth || 900) / 900, amount = light.sharpness * 1.2;
                ui.filter.innerHTML = '<svg width="0" height="0"><filter id="gu-light" x="0" y="0" width="1" height="1" color-interpolation-filters="sRGB">' +
                    '<feComponentTransfer result="tone">' +
                    '<feFuncR type="table" tableValues="' + curve(light, 1) + '"/>' +
                    '<feFuncG type="table" tableValues="' + curve(light, 0) + '"/>' +
                    '<feFuncB type="table" tableValues="' + curve(light, -1) + '"/></feComponentTransfer>' +
                    (amount ? '<feGaussianBlur in="tone" stdDeviation="' + blur.toFixed(2) + '" result="soft"/>' +
                        '<feComposite in="tone" in2="soft" operator="arithmetic" k2="' + (1 + amount) + '" k3="' + -amount + '"/>' : '') +
                    '</filter></svg>';
            }
            ui.canvas.style.filter = on ? 'url(#gu-light)' : '';
        }

        function paint() {
            if (!loaded) {
                return;
            }
            failed = '';
            var context = ui.canvas.getContext('2d');
            context.clearRect(0, 0, ui.canvas.width, ui.canvas.height);
            if (comparing) {
                drawOriginal(context);
            } else {
                context.drawImage(plainCanvas, 0, 0);
                drawAreas(context);
                drawMarks(context);
            }
            paintLight();
            ui.box.hidden = tool !== 'crop' || comparing;
            ui.shade.hidden = comparing;
            put(ui.box, edits.crop);
            put(ui.shade, edits.crop);
            paintAreas();
            paintBar();
        }

        function paintAreas() {
            var drawing = /blur|cover|highlight/.test(tool) && !comparing;
            ui.areas.hidden = !drawing;
            if (!drawing) {
                return;
            }
            while (ui.areas.children.length > edits.areas.length) {
                ui.areas.lastChild.remove();
            }
            edits.areas.forEach(function (area, i) {
                var el = ui.areas.children[i];
                if (!el) {
                    el = handles(h('div', { 'class': 'area', tabindex: '0', role: 'group' }));
                    el.append(kit.iconButton('close', 'Remove', function () { removeArea(el); }, 'remove'));
                    el.addEventListener('keydown', nudgeArea);
                    el.addEventListener('focus', function () {
                        if (selected !== areaOf(el)) {
                            selected = areaOf(el);
                            paint();
                        }
                    });
                    ui.areas.append(el);
                }
                el.hidden = tool === 'highlight';
                el.setAttribute('aria-label', (area.kind === 'blur' ? 'Blurred' : 'Blacked out') +
                    ' area. Arrow keys move it, shift and arrow keys resize it, delete removes it.');
                el.classList.toggle('selected', area === selected);
                el.classList.toggle('flip', area.x + area.w > 0.9 && area.x > 0.1);
                el.classList.toggle('little', Math.min(area.w * ui.window.clientWidth, area.h * ui.window.clientHeight) < 44);
                put(el, area);
            });
        }

        function changed() {
            var plain = blank();
            return edits.turn || edits.angle || edits.areas.length || edits.marks.length || !whole(edits.crop) ||
                Object.keys(plain.light).some(function (key) { return edits.light[key]; });
        }

        function paintBar() {
            var width = Math.round(edits.crop.w * size().w), height = Math.round(edits.crop.h * size().h);
            var tooSmall = Math.min(width, height) < MIN_SIDE;
            ui.status.textContent = failed || (tooSmall ? 'This crop is too small.'
                : edits.areas.length ? 'Next, choose who can see the original.'
                    : !whole(edits.crop) ? width + ' × ' + height + ' pixels' + (width < 750 ? ', which may look small or blurry' : '')
                        : 'The original is kept.');
            ui.status.classList.toggle('bad', !!failed);
            var any = changed();
            ui.undo.hidden = tool !== 'highlight' || !edits.marks.length;
            ui.compare.textContent = comparing ? 'Show changes' : 'Show original';
            ui.compare.hidden = ui.reset.hidden = !any;
            ui.save.textContent = saving ? 'Saving…' : !any && options.wasEdited ? 'Use the original' : 'Use this photo';
            ui.save.disabled = saving || tooSmall || (!any && !options.wasEdited);
        }

        function track(e, el, move, done) {
            e.preventDefault();
            el.setPointerCapture(e.pointerId);
            function go(ev) {
                if (ev.pointerId !== e.pointerId) { return; }
                move(ev.clientX - e.clientX, ev.clientY - e.clientY, ev);
                paint();
            }
            function end(ev) {
                if (ev.pointerId !== e.pointerId) { return; }
                el.removeEventListener('pointermove', go);
                el.removeEventListener('pointerup', end);
                el.removeEventListener('pointercancel', end);
                if (done) { done(); }
            }
            el.addEventListener('pointermove', go);
            el.addEventListener('pointerup', end);
            el.addEventListener('pointercancel', end);
        }

        function dragCrop(e) {
            if (e.button || !e.isPrimary) {
                return;
            }
            ui.box.classList.remove('lines');
            var side = e.target.dataset.side, from = edits.crop;
            var w = ui.window.clientWidth, height = ui.window.clientHeight;
            ui.box.focus({ preventScroll: true });
            track(e, ui.box, function (dx, dy) {
                edits.crop = side ? resized(from, side, dx / w, dy / height, cropRatio(), 0.05) : moved(from, dx / w, dy / height);
            });
        }

        // Keeps areas over the same thing when the photo is straightened later.
        // drawn is where the editor last put it.
        function drawn(area) {
            area.drawn = { x: area.x, y: area.y, w: area.w, h: area.h, angle: edits.angle };
        }

        function swung(point, angle) {
            var s = size(), a = (edits.angle - angle) * Math.PI / 180, z = zoom(edits.angle) / zoom(angle);
            var x = (point[0] - 0.5) * s.w, y = (point[1] - 0.5) * s.h;
            return [
                (x * Math.cos(a) - y * Math.sin(a)) * z / s.w + 0.5, (x * Math.sin(a) + y * Math.cos(a)) * z / s.h + 0.5
            ];
        }

        function follow(area) {
            var from = area.drawn, xs = [], ys = [];
            [0, 1].forEach(function (i) {
                [0, 1].forEach(function (j) {
                    var corner = swung([from.x + i * from.w, from.y + j * from.h], from.angle);
                    xs.push(within(corner[0], 0, 1));
                    ys.push(within(corner[1], 0, 1));
                });
            });
            area.x = Math.min.apply(null, xs);
            area.y = Math.min.apply(null, ys);
            area.w = Math.max.apply(null, xs) - area.x;
            area.h = Math.max.apply(null, ys) - area.y;
        }

        function followMark(mark) {
            var from = mark.drawn;
            mark.points = from.points.map(function (point) { return swung(point, from.angle); });
            mark.size = from.size * zoom(edits.angle) / zoom(from.angle);
        }

        function drawMark(e) {
            var box = ui.window.getBoundingClientRect();
            function pointOf(ev) {
                return [(ev.clientX - box.left) / box.width, (ev.clientY - box.top) / box.height].map(function (n) {
                    return Math.round(within(n, 0, 1) * 10000) / 10000;
                });
            }
            var points = [pointOf(e)], mark = { color: marker.color, size: marker.size / 200, points: points };
            ui.areas.focus({ preventScroll: true });
            track(e, ui.areas, function (dx, dy, ev) {
                var to = pointOf(ev), last = points[points.length - 1];
                if (marker.straight || ev.shiftKey) {
                    var across = Math.abs(to[0] - points[0][0]) * box.width, down = Math.abs(to[1] - points[0][1]) * box.height;
                    // nearly level or upright becomes exactly that
                    if (down < across * 0.06) { to[1] = points[0][1]; }
                    if (across < down * 0.06) { to[0] = points[0][0]; }
                    points = [points[0], to];
                } else if (Math.abs(to[0] - last[0]) * box.width + Math.abs(to[1] - last[1]) * box.height >= 2) {
                    points.push(to);
                }
                if (points.length > 1) {
                    mark.points = points;
                    mark.drawn = { points: points, size: mark.size, angle: edits.angle };
                    if (edits.marks.indexOf(mark) < 0) {
                        edits.marks.push(mark);
                    }
                }
            });
        }

        function areaOf(el) {
            return edits.areas[Array.prototype.indexOf.call(ui.areas.children, el)];
        }

        function focusArea() {
            var el = ui.areas.children[edits.areas.indexOf(selected)];
            if (el) {
                el.focus({ preventScroll: true });
            }
        }

        function dragArea(e) {
            if (e.button || !e.isPrimary || e.target.closest('.remove')) {
                return;
            }
            if (tool === 'highlight') {
                drawMark(e);
                return;
            }
            var el = e.target.closest('.area');
            var side = e.target.dataset.side;
            var fresh = !el;
            if (fresh) {
                var box = ui.window.getBoundingClientRect();
                selected = {
                    kind: tool, w: 0, h: 0,
                    x: within((e.clientX - box.left) / box.width, 0, 1), y: within((e.clientY - box.top) / box.height, 0, 1)
                };
                drawn(selected);
                edits.areas.push(selected);
            } else {
                selected = areaOf(el);
            }
            var area = selected, from = copy(area);
            track(e, ui.areas, function (dx, dy) {
                var by = { x: dx / ui.window.clientWidth, y: dy / ui.window.clientHeight };
                if (fresh) {
                    var x = within(from.x + by.x, 0, 1), y = within(from.y + by.y, 0, 1);
                    Object.assign(area, {
                        x: Math.min(x, from.x), y: Math.min(y, from.y), w: Math.abs(x - from.x), h: Math.abs(y - from.y)
                    });
                } else {
                    Object.assign(area, side ? resized(from, side, by.x, by.y, 0, 0.01) : moved(from, by.x, by.y));
                }
                drawn(area);
            }, function () {
                if (area.w < 0.01 || area.h < 0.01) {
                    edits.areas = edits.areas.filter(function (other) { return other !== area; });
                    selected = null;
                }
                paint();
                focusArea();
            });
            paint();
        }

        function removeArea(el) {
            var area = areaOf(el);
            edits.areas = edits.areas.filter(function (other) { return other !== area; });
            selected = null;
            paint();
            holder.focus({ preventScroll: true });
        }

        function nudge(e, from, ratio, change) {
            var by = { ArrowLeft: [-0.01, 0], ArrowRight: [0.01, 0], ArrowUp: [0, -0.01], ArrowDown: [0, 0.01] }[e.key];
            if (by) {
                e.preventDefault();
                change(e.shiftKey ? resized(from, by[0] ? 'e' : 's', by[0], by[1], ratio, 0.02) : moved(from, by[0], by[1]));
                paint();
            }
        }

        function nudgeArea(e) {
            var area = areaOf(e.currentTarget);
            if (e.key === 'Delete' || e.key === 'Backspace') {
                e.preventDefault();
                removeArea(e.currentTarget);
            } else {
                nudge(e, area, 0, function (box) {
                    Object.assign(area, box);
                    drawn(area);
                });
            }
        }

        function still(on) {
            ui.tools.inert = ui.options.inert = ui.photo.inert = on;
        }

        function save() {
            if (saving || !loaded) {
                return;
            }
            saving = true;
            still(true);
            paintBar();
            options.onSave(changed() ? copy(edits) : null).catch(function (error) {
                saving = false;
                still(false);
                failed = error.message;
                paintBar();
            });
        }

        build();
        ui.tabs.crop.setAttribute('aria-pressed', 'true');
        ui.status.textContent = 'Loading the photo…';
        ui.save.textContent = 'Use this photo';
        ui.save.disabled = ui.tools.inert = true;
        ui.undo.hidden = ui.compare.hidden = ui.reset.hidden = true;
        ui.frame.style.visibility = 'hidden';
        var watch = new ResizeObserver(fit);
        watch.observe(ui.photo);
        img.onload = function () {
            loaded = true;
            ui.tools.inert = false;
            ui.frame.style.visibility = '';
            redraw();
            choose(tool);
            before = JSON.stringify(edits);
        };
        img.onerror = function () {
            if (photo.url && !retried) {
                retried = true;
                img.src = photo.url;
                return;
            }
            ui.status.textContent = 'The photo could not be loaded. Close this and try again.';
            ui.status.classList.add('bad');
        };
        img.src = options.src;

        this.changed = function () {
            return loaded && !saving && JSON.stringify(edits) !== before;
        };

        this.close = function () {
            watch.disconnect();
            img.onload = img.onerror = null;
            holder.textContent = '';
        };
    }

    window.GUPhotoEditor = Editor;
})();
