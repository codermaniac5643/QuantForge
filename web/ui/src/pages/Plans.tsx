// Plans: the plan a signed-in user is on and what a plan will control.
// Payment is a later piece: the section is here so the page has its final
// shape, but nothing charges anyone. Plan names, limits and prices are not
// decided yet, so this page states none.
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Grid} from '@astryxdesign/core/Grid';
import {Heading} from '@astryxdesign/core/Heading';
import {HStack} from '@astryxdesign/core/HStack';
import {Table, proportional, type TableColumn} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {VStack} from '@astryxdesign/core/VStack';

type Feature = {id: string; feature: string; why: string};

/** What a plan will set a limit on: the parts of QuantForge that cost money or compute to run. */
const FEATURES: Feature[] = [
  {id: 'import', feature: 'Papers imported', why: 'PDF uploads and arXiv imports are stored and read for you'},
  {id: 'extract', feature: 'Strategy extractions', why: 'Each extraction makes paid model calls: screening, routing, extraction, validation'},
  {id: 'backtest', feature: 'Backtests', why: 'Runs on market data across years, case by case'},
  {id: 'accounts', feature: 'Paper trading accounts', why: 'Each account is marked to market every trading day'},
  {id: 'agent', feature: 'Agent chat and daily notes', why: 'The agent answers with a paid model'},
  {id: 'prices', feature: 'Live prices', why: 'A market data feed while the market is open'},
];

export function Plans() {
  const columns: TableColumn<Feature>[] = [
    {key: 'feature', header: 'What a plan sets', width: proportional(1.2), renderCell: f => <Text weight="semibold">{f.feature}</Text>},
    {key: 'why', header: 'Why it is limited', width: proportional(2.4), renderCell: f => <Text color="secondary">{f.why}</Text>},
    {key: 'preview', header: 'Your plan now', align: 'end', renderCell: () => <Token label="Included" size="sm" color="green" />},
  ];

  return (
    <VStack gap={6}>
      <Card padding={8} elevation="high">
        <HStack gap={6} wrap="wrap" hAlign="between" vAlign="end">
          <VStack gap={2}>
            <Text type="supporting" color="secondary">Your plan</Text>
            <Heading level={1} type="display-1">Preview</Heading>
            <Text color="secondary">Everything is included while QuantForge is being tested.</Text>
          </VStack>
          <Token label="No charge" color="green" />
        </HStack>
      </Card>

      <Card padding={6}>
        <VStack gap={4}>
          <VStack gap={1}>
            <Heading level={2}>What plans will cover</Heading>
            <Text type="supporting" color="secondary">
              Paid plans will set how much of each you can use in a month. Their names, limits and prices come later.
            </Text>
          </VStack>
          <Table data={FEATURES} columns={columns} idKey="id" />
        </VStack>
      </Card>

      <Grid columns={{minWidth: 300, max: 2}} gap={4}>
        <Card padding={6}>
          <VStack gap={3}>
            <Heading level={2}>Payment</Heading>
            <Text color="secondary">
              Payment arrives with the paid plans. Until then nothing is charged and no payment details are asked for.
            </Text>
            <HStack>
              <Button label="Add a payment method" isDisabled tooltip="Payment comes with the paid plans" />
            </HStack>
          </VStack>
        </Card>
        <Card padding={6}>
          <VStack gap={3}>
            <Heading level={2}>Your usage</Heading>
            <Text color="secondary">
              Once plans have limits, this shows how much of each you have used this month and when it resets.
            </Text>
          </VStack>
        </Card>
      </Grid>
    </VStack>
  );
}
