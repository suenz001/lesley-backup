const { search, SafeSearchType } = require('duck-duck-scrape');

async function doSearch(query) {
    try {
        const results = await search(query, {
            safeSearch: SafeSearchType.MODERATE
        });
        console.log(JSON.stringify(results.results.slice(0, 5), null, 2));
    } catch (e) {
        console.error(e);
        process.exit(1);
    }
}

const query = process.argv.slice(2).join(' ');
if (!query) process.exit(1);
doSearch(query);
