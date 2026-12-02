let stockActivity = null;
let activityLoading = false;
let activityRequest = 0;
let activeStockCode = null;

async function loadStockActivity(force = false) {
    if (activityLoading || (stockActivity && !force)) return;
    const request = ++activityRequest;
    activityLoading = true;
    document.getElementById('activity-refresh').disabled = true;
    document.getElementById('activity-summary').textContent = '正在彙整近 30 日持股增減…';
    try {
        let response;
        try {
            response = await fetch('/api/stock-activity', {cache: 'no-store'});
            if (!response.ok || !(response.headers.get('content-type') || '').includes('application/json')) throw new Error('No backend');
        } catch (error) {
            response = await fetch('./data/stock_activity_30d.json', {cache: 'no-store'});
        }
        if (!response.ok) throw new Error('近 30 日統計暫時無法讀取，請點選「重新載入」再試一次。');
        const data = await response.json();
        if (!Array.isArray(data.stocks) || !Array.isArray(data.coverage) || !data.start_date || !data.end_date) throw new Error('近 30 日統計格式不完整。');
        if (request !== activityRequest) return;
        stockActivity = data;
        renderStockActivity();
        if (activeStockCode && document.getElementById('activity-dialog').open) openStockActivity(activeStockCode);
    } catch (error) {
        // Keep previous results during loading, but remove them on failure so
        // an outdated ranking cannot appear to belong to a newer window.
        stockActivity = null;
        document.getElementById('activity-summary').textContent = error.message || '統計讀取失敗，請稍後重試。';
        document.getElementById('activity-added').innerHTML = '<div class="activity-empty">資料尚未載入</div>';
        document.getElementById('activity-reduced').innerHTML = '<div class="activity-empty">資料尚未載入</div>';
        document.getElementById('activity-added-count').textContent = '—';
        document.getElementById('activity-reduced-count').textContent = '—';
        document.getElementById('activity-update').textContent = '更新資料未取得';
        document.getElementById('activity-coverage').innerHTML = '';
        closeStockActivity();
    } finally {
        activityLoading = false;
        document.getElementById('activity-refresh').disabled = false;
    }
}

function activityNumber(value) { return Number(value).toLocaleString('zh-TW', {maximumFractionDigits: 3}); }

function activityRanking(data, direction, sort = 'shares', query = '') {
    const needle = query.trim().toLocaleLowerCase();
    const key = direction + '_' + (['shares', 'count', 'etfs'].includes(sort) ? sort : 'shares');
    return data.stocks.filter(stock => stock[direction + '_shares'] > 0 &&
        (!needle || `${stock.code} ${stock.name}`.toLocaleLowerCase().includes(needle)))
        .sort((a, b) => b[key] - a[key] || b[direction + '_shares'] - a[direction + '_shares'] || a.code.localeCompare(b.code));
}

function renderStockActivity() {
    if (!stockActivity) return;
    const data = stockActivity;
    const query = document.getElementById('activity-search').value;
    const sort = document.getElementById('activity-sort').value || 'shares';
    const observed = data.coverage.filter(fund => fund.first_date).length;
    const partial = data.coverage.filter(fund => !fund.first_date || fund.first_date >= data.start_date || fund.excluded_days > 0);
    document.getElementById('activity-summary').textContent = `${detailDate(data.start_date)} — ${detailDate(data.end_date)} · 30 個日曆日 · ${data.fund_count} 檔 ETF · ${activityNumber(data.event_count)} 筆持股異動。各方向獨立累計，同一個股可同時出現於新增與減少。`;
    document.getElementById('activity-update').textContent = `資料更新：${present(data.updated_at) ? new Date(data.updated_at).toLocaleString('zh-TW', {timeZone:'Asia/Taipei'}) : detailDate(data.end_date)}`;
    for (const direction of ['added', 'reduced']) {
        const rows = activityRanking(data, direction, sort, query);
        const positive = direction === 'added';
        document.getElementById('activity-' + direction + '-count').textContent = rows.length + ' 檔';
        document.getElementById('activity-' + direction).innerHTML = rows.length ? `<table><thead><tr><th>#</th><th>個股</th><th class="numeric">累計${positive ? '新增' : '減少'}股數</th><th class="numeric">次數／ETF</th></tr></thead><tbody>${rows.map((stock, index) => `<tr><td class="activity-rank">${index + 1}</td><td><button class="activity-stock" type="button" data-stock="${escapeHtml(stock.code)}" aria-haspopup="dialog" onclick="openStockActivity(this.dataset.stock)"><span class="code">${escapeHtml(stock.code)} ↗</span><span class="activity-stock-name">${escapeHtml(stock.name)}</span></button></td><td class="numeric"><div class="activity-amount ${positive ? 'positive' : 'negative'}">${positive ? '+' : '−'}${activityNumber(stock[direction + '_shares'])}</div><div class="activity-lots">${stock.lot_size === 1000 ? activityNumber(stock[direction + '_shares'] / 1000) + ' 張' : '股（不換算台股張數）'}</div></td><td class="numeric">${activityNumber(stock[direction + '_count'])} 次<div class="activity-lots">${stock[direction + '_etfs']} 檔 ETF</div></td></tr>`).join('')}</tbody></table>` : `<div class="activity-empty">${query ? '找不到符合條件的個股。' : `期間內沒有可計算的${positive ? '新增' : '減少'}紀錄。`}</div>`;
    }
    document.getElementById('activity-coverage').innerHTML = `<p>${escapeHtml(data.note || '')}</p><details><summary>資料涵蓋與略過情況 · ${observed} 檔有快照${partial.length ? `，${partial.length} 檔有期間不足或略過紀錄` : ''}</summary><p>僅統計可比較的快照，不把缺漏當作零買賣。異動次數＝一檔 ETF 在一個資料日對一檔個股的增減紀錄。</p><ul>${data.coverage.map(fund => `<li>${escapeHtml(fund.etf_code)} ${escapeHtml(fund.etf_name)}：${fund.first_date ? `${detailDate(fund.first_date)} → ${detailDate(fund.last_date)}` : '無有效快照'}；已比較 ${fund.compared_days} 日、重複資料 ${fund.unchanged_days} 日、缺少基準／來源切換／股數不完整略過 ${fund.excluded_days} 日。</li>`).join('')}</ul>${data.unreadable_archives?.length ? `<p>有 ${data.unreadable_archives.length} 份歷史檔案無法讀取，統計可能不完整。</p>` : ''}</details>`;
}

function openStockActivity(code) {
    const stock = stockActivity?.stocks.find(row => row.code === code);
    if (!stock) return;
    activeStockCode = code;
    document.getElementById('activity-detail-title').textContent = `${stock.code} · ${stock.name}`;
    document.getElementById('activity-detail-period').textContent = `${detailDate(stockActivity.start_date)} — ${detailDate(stockActivity.end_date)} · 每日 ETF 持股增減`;
    const dates = [...new Set(stock.events.map(event => event.date))].sort().reverse();
    document.getElementById('activity-day').innerHTML = `<option value="all">全部異動日（${dates.length} 日）</option>` + dates.map(date => `<option value="${escapeHtml(date)}">${detailDate(date)}</option>`).join('');
    document.getElementById('activity-day').value = 'all';
    document.getElementById('activity-detail-kpis').innerHTML = [
        ['累計新增', '+' + activityNumber(stock.added_shares), 'positive'],
        ['累計減少', '−' + activityNumber(stock.reduced_shares), 'negative'],
        ['淨增減股數', (stock.added_shares >= stock.reduced_shares ? '+' : '−') + activityNumber(Math.abs(stock.added_shares - stock.reduced_shares)), stock.added_shares >= stock.reduced_shares ? 'positive' : 'negative'],
        ['異動次數', activityNumber(stock.added_count + stock.reduced_count), ''],
    ].map(([label, value, color]) => `<div class="detail-kpi"><span>${label}</span><strong class="${color}">${value}</strong></div>`).join('');
    renderStockActivityDays();
    const dialog = document.getElementById('activity-dialog');
    if (!dialog.open) dialog.showModal();
}

function renderStockActivityDays() {
    const stock = stockActivity?.stocks.find(row => row.code === activeStockCode);
    if (!stock) return;
    const selected = document.getElementById('activity-day').value || 'all';
    const events = stock.events.filter(event => selected === 'all' || event.date === selected);
    const dates = [...new Set(events.map(event => event.date))].sort().reverse();
    const kind = {new: '新納入', increase: '加碼', decrease: '減碼', exit: '全數減少'};
    document.getElementById('activity-detail-days').innerHTML = dates.map(date => {
        const daily = events.filter(event => event.date === date).sort((a, b) => Math.abs(b.delta_shares) - Math.abs(a.delta_shares));
        const added = daily.reduce((sum, event) => sum + Math.max(event.delta_shares, 0), 0);
        const reduced = daily.reduce((sum, event) => sum + Math.max(-event.delta_shares, 0), 0);
        return `<section class="activity-day"><div class="activity-day-header"><strong>${detailDate(date)}</strong><span>${daily.length} 檔 ETF · 新增 ${activityNumber(added)} 股 ／ 減少 ${activityNumber(reduced)} 股</span></div><div class="table-scroll"><table><thead><tr><th>ETF</th><th>類型／比較區間</th><th class="numeric">前次股數</th><th class="numeric">本次股數</th><th class="numeric">增減股數</th><th class="numeric">增減張數</th></tr></thead><tbody>${daily.map(event => `<tr><td><button type="button" class="activity-etf-link" data-etf="${escapeHtml(event.etf_code)}" onclick="openActivityEtf(this.dataset.etf)">${escapeHtml(event.etf_code)}</button><div class="activity-stock-name">${escapeHtml(event.etf_name)}</div></td><td>${kind[event.kind] || '持股異動'}<div class="activity-lots">${detailDate(event.previous_date)} → ${detailDate(event.date)}<br>${event.date_basis === 'issuer' ? '官方基準日' : '抓取資料日'}</div></td><td class="numeric">${activityNumber(event.previous_shares)}</td><td class="numeric">${activityNumber(event.shares)}</td><td class="numeric ${event.delta_shares > 0 ? 'positive' : 'negative'}">${event.delta_shares > 0 ? '+' : '−'}${activityNumber(Math.abs(event.delta_shares))}</td><td class="numeric">${event.delta_lots === null ? '—' : (event.delta_lots > 0 ? '+' : '−') + activityNumber(Math.abs(event.delta_lots))}</td></tr>`).join('')}</tbody></table></div></section>`;
    }).join('') || '<div class="activity-empty">這一天沒有可比較的持股異動。</div>';
}

function closeStockActivity() {
    activeStockCode = null;
    document.getElementById('activity-dialog').close();
}

function openActivityEtf(code) {
    closeStockActivity();
    return openEtfDetails(code);
}

document.getElementById('activity-dialog').addEventListener('cancel', () => { activeStockCode = null; });
