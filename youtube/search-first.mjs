import { Innertube } from 'youtubei.js';
import { createInterface } from 'node:readline';

let fastYoutube;
let normalYoutube;
let streamYoutube;

async function search(query) {
  let results;
  try {
    fastYoutube ??= await Innertube.create({
      retrieve_player: false,
      generate_session_locally: true,
    });
    results = await fastYoutube.search(query);
    if (!results.videos?.length) throw new Error('Hızlı arama sonuç vermedi.');
  } catch (fastError) {
    console.error('Hızlı arama kullanılamadı, normal arama deneniyor:', fastError.message);
    normalYoutube ??= await Innertube.create();
    results = await normalYoutube.search(query);
  }
  const videos = results.videos.slice(0, 10)
    .map((video) => ({
      id: video.id,
      title: video.title?.toString() || query,
    }))
    .filter((video) => video.id);
  if (!videos.length) throw new Error('Video bulunamadi.');
  const first = videos[0];
  return { id: first.id, title: first.title, count: videos.length, videos };
}

if (process.argv[2] === '--server') {
  const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
  for await (const line of lines) {
    try {
      const request = JSON.parse(line);
      if (request?.op === 'audio_url') {
        const id = request.id;
        if (typeof id !== 'string' || !/^[A-Za-z0-9_-]{11}$/.test(id)) {
          throw new Error('Gecersiz video kimligi.');
        }
        streamYoutube ??= await Innertube.create({ generate_session_locally: true });
        const format = await streamYoutube.getStreamingData(id, {
          type: 'audio', quality: 'best',
        });
        if (!format.url?.startsWith('https://')) throw new Error('Ses adresi alinamadi.');
        console.log('CBTC_URL=' + JSON.stringify(format.url));
        continue;
      }
      const query = request;
      if (typeof query !== 'string' || !query.trim()) throw new Error('Arama metni bos.');
      console.log('CBTC_RESULT=' + JSON.stringify(await search(query.trim())));
    } catch (error) {
      console.log('CBTC_ERROR=' + JSON.stringify(error.message));
    }
  }
} else {
  const query = process.argv.slice(2).join(' ').trim();
  if (!query) {
    console.error('Arama metni bos.');
    process.exit(2);
  }
  try {
    console.log('CBTC_RESULT=' + JSON.stringify(await search(query)));
  } catch (error) {
    console.error('Arama hatasi:', error.message);
    process.exitCode = 1;
  }
}
