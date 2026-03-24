/**
 * step1_scrape.js — 知乎作者文章批量抓取脚本 v2
 *
 * 修复说明：
 *   v1 用 /api/v4/articles/{id}?include=content 获取正文，但该接口需要 ZSE 安全令牌，返回 403。
 *   v2 改为两个备选策略，自动选择可用的：
 *     策略 A：列表 API 追加 include=data[*].content（最快，无需额外请求）
 *     策略 B：单篇详情 API + 从 Cookie 读取 _xsrf 令牌注入请求头
 *
 * 使用方法：
 *   1. Chrome 打开 https://www.zhihu.com（确认已登录）
 *   2. F12 → Console → 输入 allow pasting → Enter
 *   3. 粘贴本脚本 → Enter
 *   4. 等待约 30-60 秒，浏览器自动下载 {YOUR_AUTHOR}_articles.json
 *   5. 文件放到项目根目录 → 运行 python step2_import.py --author YOUR_AUTHOR --file {YOUR_AUTHOR}_articles.json
 */

(async function scrapeZhihu() {
  const AUTHOR      = 'YOUR_ZHIHU_USERNAME';  // ← 修改为目标作者的知乎用户名（URL slug）
  const CONCURRENCY = 3;     // 并发数（勿调高）
  const BATCH_DELAY = 1000;  // 每批间隔 ms

  // ── 读取 XSRF 令牌（策略 B 备用）────────────────────────────────────────────
  const xsrfRaw   = document.cookie.split('; ').find(c => c.startsWith('_xsrf='));
  const xsrfToken = xsrfRaw ? decodeURIComponent(xsrfRaw.split('=')[1]) : null;
  console.log(xsrfToken
    ? `🔑 XSRF token 已读取: ${xsrfToken.slice(0, 8)}...`
    : '⚠ 未找到 _xsrf cookie，策略 B 可能失败');

  // ── Phase 1: 获取全部文章列表（同时尝试获取 content）────────────────────────

  const articles = [];
  let   offset   = 0;
  const limit    = 20;
  let   listHasContent = false;  // 标记列表接口是否返回了正文

  console.log('\n📋 Phase 1: 获取文章列表（策略 A：列表接口附带 content）...');

  while (true) {
    const url = `/api/v4/members/${AUTHOR}/articles`
      + `?offset=${offset}&limit=${limit}&sort_by=created`
      + `&include=data%5B*%5D.content`;  // 请求正文字段

    const r = await fetch(url);
    if (!r.ok) {
      console.error(`[ERR] 列表 API ${r.status}，请确认已登录 zhihu.com`);
      return;
    }

    const d = await r.json();

    d.data.forEach(a => {
      const content = a.content || '';
      if (content) listHasContent = true;
      articles.push({
        id:         String(a.id),
        title:      a.title,
        created:    a.created,
        excerpt:    (a.excerpt || '').replace(/<[^>]+>/g, '').slice(0, 200),
        content,                          // 策略 A：可能已有内容
        word_count: content.length,
      });
    });

    const total = d.paging.totals;
    console.log(`  列表 ${articles.length} / ${total} 篇${listHasContent ? ' ✓有正文' : ''}`);

    if (d.paging.is_end || !d.data.length) break;
    offset += limit;
    await new Promise(r => setTimeout(r, 500));
  }

  // 判断是否需要策略 B
  const needFallback = !listHasContent;
  if (listHasContent) {
    console.log('\n✅ 策略 A 成功：列表接口已返回正文，无需额外请求');
  } else {
    console.log('\n⚠ 策略 A：列表接口未返回正文，切换策略 B（详情接口 + XSRF）...');
  }

  // ── Phase 2（仅策略 B 需要）：逐篇请求正文 ───────────────────────────────────

  if (needFallback) {
    const headers = {};
    if (xsrfToken) headers['x-xsrftoken'] = xsrfToken;

    // 先用第一篇测试策略 B 是否可行
    console.log('\n🧪 测试策略 B...');
    const testId = articles[0]?.id;
    if (testId) {
      try {
        const tr = await fetch(`/api/v4/articles/${testId}?include=content`, { headers });
        const td = await tr.json();
        if (tr.ok && td.content) {
          console.log('  ✅ 策略 B 可行（详情接口 + XSRF 有效）');
        } else {
          console.warn(`  ⚠ 策略 B 测试：HTTP ${tr.status}，content 字段为空`);
          console.warn('  → 将尝试直接抓取文章页面 HTML（策略 C）');
        }
      } catch (e) {
        console.warn('  ⚠ 策略 B 测试失败:', e.message);
      }
    }

    console.log('\n📄 Phase 2: 逐篇获取正文...');

    for (let i = 0; i < articles.length; i += CONCURRENCY) {
      const batch = articles.slice(i, i + CONCURRENCY);

      await Promise.all(batch.map(async art => {
        if (art.content) return; // 策略 A 已填充则跳过

        // 策略 B：详情 API + XSRF
        try {
          const r = await fetch(`/api/v4/articles/${art.id}?include=content`, { headers });
          if (r.ok) {
            const d = await r.json();
            if (d.content) {
              art.content    = d.content;
              art.word_count = d.content.length;
              return;
            }
          }
        } catch (_) {}

        // 策略 C（最终备用）：抓取页面 HTML，提取 js-initialData
        try {
          const r = await fetch(`/p/${art.id}`);
          if (r.ok) {
            const html  = await r.text();
            const match = html.match(/<script id="js-initialData" type="text\/json">([\s\S]+?)<\/script>/);
            if (match) {
              const data    = JSON.parse(match[1]);
              const content = data?.initialState?.entities?.articles?.[art.id]?.content || '';
              if (content) {
                art.content    = content;
                art.word_count = content.length;
                return;
              }
            }
          }
        } catch (_) {}

        // 全部策略失败
        art.content    = '';
        art.word_count = 0;
        console.warn(`  ⚠ ${art.id}「${art.title.slice(0, 20)}」所有策略均失败`);
      }));

      const done = Math.min(i + CONCURRENCY, articles.length);
      const ok   = articles.slice(0, done).filter(a => a.content).length;
      console.log(`  正文 ${done}/${articles.length}，已有内容 ${ok} 篇`);

      if (done < articles.length) await new Promise(r => setTimeout(r, BATCH_DELAY));
    }
  }

  // ── Phase 3: 汇总 & 下载 JSON ────────────────────────────────────────────────

  const withContent = articles.filter(a => a.content && a.content.length > 0);
  const empty       = articles.length - withContent.length;

  console.log(`\n📊 结果汇总:`);
  console.log(`   总计:   ${articles.length} 篇`);
  console.log(`   有正文: ${withContent.length} 篇`);
  console.log(`   无正文: ${empty} 篇`);

  if (empty > 0) {
    console.warn(`\n⚠ ${empty} 篇无法获取正文。常见原因：付费文章 / API 权限限制`);
  }

  const blob = new Blob(
    [JSON.stringify(articles, null, 2)],
    { type: 'application/json' }
  );
  const a    = document.createElement('a');
  a.href     = URL.createObjectURL(blob);
  a.download = `${AUTHOR}_articles.json`;
  a.click();

  console.log(`\n✅ 完成！已下载 ${AUTHOR}_articles.json`);
  console.log(`   下一步：文件放到项目根目录 → python step2_import.py --author ${AUTHOR} --file ${AUTHOR}_articles.json`);

  return { total: articles.length, withContent: withContent.length };
})();
