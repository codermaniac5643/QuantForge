// Charts: the white trading-chart page (/charts/) shown inside the app, under
// the navbar. It keeps its own look: a chart reads best on white. A share or a
// trade in the address (#/charts?symbol=X or ?trade=id) opens straight on it.
import {Card} from '@astryxdesign/core/Card';
import {HStack} from '@astryxdesign/core/HStack';
import {Link} from '@astryxdesign/core/Link';
import {Text} from '@astryxdesign/core/Text';
import {VStack} from '@astryxdesign/core/VStack';
import type {Route} from '../router';

export function Charts({route}: {route: Route}) {
  const q = new URLSearchParams();
  for (const key of ['symbol', 'tf', 'trade']) {
    const value = route.query.get(key);
    if (value) q.set(key, value);
  }
  const src = `/charts/${q.size ? `?${q}` : ''}`;
  return (
    <VStack gap={2}>
      <HStack hAlign="between" vAlign="center" gap={3} wrap="wrap">
        <Text type="supporting" color="secondary">
          Every NSE share on the same adjusted prices the backtests use, with the Nifty 200 band and each paper fill as an arrow.
        </Text>
        <Link href={src} isExternalLink>Open in its own tab</Link>
      </HStack>
      <Card padding={0} style={{overflow: 'hidden'}}>
        <iframe
          key={src}
          src={src}
          title="Charts"
          style={{display: 'block', width: '100%', height: 'calc(100dvh - 9rem)', minHeight: '34rem', border: 0}}
        />
      </Card>
    </VStack>
  );
}
