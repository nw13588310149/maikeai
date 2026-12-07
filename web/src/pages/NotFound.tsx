/* 临时：基础件自查用的陈列页，查完立刻换回 404。 */
import { Bell, Compass, CreditCard, Search, Trash2 } from 'lucide-react'
import { useState } from 'react'

import { DailyBarChart, TrendLineChart, CHART_COLORS } from '@/components/charts/SvgCharts'
import { Button, LinkButton } from '@/components/ui/button'
import { FilterChips, Segmented, Slider, Stepper, Switch, TabPanel, Tabs } from '@/components/ui/controls'
import { Avatar, Badge, Card, KV, ListGroup, ListItem, Pill, ProgressBar as UsageBar, SectionTitle } from '@/components/ui/data'
import { CardSkeleton, Empty, ErrorState, Notice, PageLoading, ProgressBar, Skeleton, Spinner, toast } from '@/components/ui/feedback'
import { Checkbox, Field, Input, NativeSelect, PasswordInput, TagInput, Textarea } from '@/components/ui/form'
import { QR } from '@/components/ui/qr'

const days = Array.from({ length: 14 }, (_, i) => `2026-11-${String(20 + i > 30 ? i - 10 : 20 + i).padStart(2, '0')}`)

export default function NotFound() {
  const [tab, setTab] = useState('a')
  const [seg, setSeg] = useState('a')
  const [chip, setChip] = useState('all')
  const [on, setOn] = useState(true)
  const [n, setN] = useState<number | null>(3)
  const [score, setScore] = useState(60)
  const [tags, setTags] = useState(['杭州烘焙', '少糖面包', '生日蛋糕预订'])
  const [sel, setSel] = useState('')
  const [ck, setCk] = useState(true)
  return (
    <div className="mx-auto w-full max-w-[1240px] space-y-5 px-4 pb-12 pt-5 lg:px-8">
      <section className="card space-y-4 p-5 lg:p-6" id="g-controls">
        <SectionTitle action={<Button size="sm" variant="outline">小操作</Button>}>页签与分段</SectionTitle>
        <Tabs
          value={tab}
          onChange={setTab}
          items={[
            { value: 'a', label: '意向客户' },
            { value: 'b', label: '等你确认', badge: <span className="pill pill-warning sky-num">5</span> },
            { value: 'c', label: '已发出' },
            { value: 'd', label: '黑名单' },
            { value: 'e', label: '设置与说明' },
          ]}
        >
          <TabPanel value="a" className="pt-3 text-[13px] text-navy-2">面板 A</TabPanel>
          <TabPanel value="b" className="pt-3 text-[13px] text-navy-2">面板 B</TabPanel>
        </Tabs>
        <div className="flex flex-wrap items-center gap-3">
          <Segmented value={seg} onChange={setSeg} options={[{ value: 'a', label: '图文' }, { value: 'b', label: '混剪视频' }, { value: 'c', label: 'AI 视频' }]} />
          <Segmented value={seg} onChange={setSeg} className="flex-wrap" options={[{ value: 'a', label: '优先用我上传的' }, { value: 'b', label: '只用我上传的' }, { value: 'c', label: '全部由 AI 生成' }, { value: 'd', label: '再来一个很长的选项' }]} />
        </div>
        <FilterChips
          value={chip}
          onChange={setChip}
          options={[
            { value: 'all', label: '全部', count: 12 },
            { value: 'review', label: '等你确认', count: 3 },
            { value: 'making', label: '制作中', count: 1 },
            { value: 'done', label: '已发布', count: 8 },
            { value: 'fail', label: '要处理', count: 0 },
          ]}
        />
        <div className="flex flex-wrap items-center gap-5">
          <Switch checked={on} onChange={setOn} label="开关" />
          <Switch checked={!on} onChange={(v) => setOn(!v)} label="开关2" />
          <Switch checked onChange={() => {}} disabled label="禁用" />
          <Stepper value={n} onChange={setN} min={1} max={14} suffix="个" label="数量" />
          <Stepper value={n} onChange={setN} min={1} max={14} label="数量2" />
          <Stepper value={n} onChange={setN} min={1} max={14} suffix="条" invalid label="数量3" />
          <Stepper value={20} onChange={setN} suffix="秒" disabled label="数量4" />
        </div>
        <div className="flex max-w-[360px] items-center gap-4">
          <Slider value={score} onChange={setScore} min={0} max={100} step={5} label="分数" />
          <span className="sky-num w-10 text-right text-[24px]">{score}</span>
        </div>
      </section>

      <section className="card grid gap-5 p-5 sm:grid-cols-2 lg:p-6" id="g-form">
        <Field label="店名" required hint="顾客在平台上看到的名字">{(id) => <Input id={id} placeholder="比如：麦田小作" />}</Field>
        <Field label="搜索">{(id) => <Input id={id} icon={<Search className="h-4 w-4" />} placeholder="搜昵称或评论" />}</Field>
        <Field label="手机号" required error="手机号要 11 位，现在是 9 位">{(id, d) => <Input id={id} aria-describedby={d} invalid defaultValue="139571260" />}</Field>
        <Field label="不可改">{(id) => <Input id={id} disabled defaultValue="WS-1" />}</Field>
        <Field label="密码">{(id) => <PasswordInput id={id} defaultValue="abcdefgh" />}</Field>
        <Field label="平台">{(id) => <NativeSelect id={id} value={sel} onChange={setSel} options={[{ value: '', label: '全部平台' }, { value: 'xhs', label: '小红书' }, { value: 'dy', label: '抖音' }, { value: 'x', label: '视频号（暂未开放）', disabled: true }]} />}</Field>
        <Field label="补充要求" hint="最多 300 字">{(id) => <Textarea id={id} placeholder="比如：一定要提到本周买一送一" />}</Field>
        <Field label="关键词">{(id) => <TagInput id={id} values={tags} onChange={setTags} maxItems={6} />}</Field>
        <div>
          <Checkbox checked={ck} onChange={setCk}>图文：标题、正文、配图</Checkbox>
          <Checkbox checked={!ck} onChange={(v) => setCk(!v)}>混剪视频：用你上传的片段剪，带配音和字幕，这一行故意写长一点看换行以后对不对得齐</Checkbox>
          <Checkbox checked onChange={() => {}} disabled>不能改的一项</Checkbox>
          <Checkbox checked={false} onChange={() => {}} invalid>没勾的必选项</Checkbox>
        </div>
        <div className="flex flex-wrap items-start gap-2">
          <Button size="sm" variant="outline" onClick={() => toast.success('已添加到黑名单')}>成功提示</Button>
          <Button size="sm" variant="outline" onClick={() => toast.error('没发出去：账号掉线了，去账号页重新扫码登录后再试一次')}>出错提示</Button>
          <Button size="sm" variant="outline" onClick={() => toast('已复制')}>普通提示</Button>
          <Spinner />
        </div>
      </section>

      <section className="card space-y-3 p-5 lg:p-6" id="g-notice">
        <Notice>余额卡兑换后，回到刚才的订单选「余额支付」即可完成购买。</Notice>
        <Notice kind="warning" action={<LinkButton to="/plan" size="sm" variant="outline">看套餐</LinkButton>}>套餐还有 3 天到期（示例）。续费后接着用，数据都在。</Notice>
        <Notice kind="error" action={<Button size="sm" variant="outline">重试</Button>}>没取到接入状态：网络连接失败，请检查网络后重试。</Notice>
        <Notice kind="success">已提交，客服核对到账后立即开通（服务时间内一般 10 分钟内），开通后会发消息通知你。</Notice>
        <ProgressBar value={0.4} label="进度" />
        <ProgressBar value={0.92} label="容量" tone="alert" />
        <ProgressBar value={1} label="出错" tone="danger" />
        <ProgressBar value={0} label="空" />
        <UsageBar used={120} total={300} leftLabel="本月 AI 额度" rightLabel="120 / 300" />
        <UsageBar used={290} total={300} leftLabel="本月 AI 额度" rightLabel="290 / 300" />
      </section>

      <div className="grid gap-5 lg:grid-cols-2" id="g-empty">
        <Empty icon={<Compass />} title="这个页面找不到了" desc="网址可能输错了，或者这个页面已经挪了地方。回首页接着用就行。" action={<LinkButton to="/">回首页</LinkButton>} />
        <section className="card p-5 lg:p-6">
          <SectionTitle>邀请记录</SectionTitle>
          <Empty title="还没有人用你的邀请码注册" desc="把上面的邀请链接发给朋友，对方注册后会出现在这里。" action={<Button variant="outline" size="sm">复制链接</Button>} />
        </section>
        <ErrorState error={new Error('网络连接失败，请检查网络后重试')} onRetry={() => {}} />
        <section className="card p-5 lg:p-6">
          <ErrorState error={null} />
        </section>
        <Empty tone="neutral" size="sm" icon={<CreditCard />} title="灰色小号" desc="不想强调的时候。" />
      </div>

      <div className="grid gap-5 lg:grid-cols-2" id="g-loading">
        <CardSkeleton rows={3} />
        <section className="card p-5 lg:p-6"><PageLoading /></section>
        <Skeleton className="h-9 w-full max-w-[420px]" />
      </div>

      <div className="grid gap-5 lg:grid-cols-2" id="g-data">
        <Card className="p-5 lg:p-6">
          <SectionTitle action={<a className="text-[13px] font-medium text-brand hover:text-brand-deep" href="#x">查看全部</a>}>标签与头像</SectionTitle>
          <div className="flex flex-wrap items-center gap-2">
            <Pill>草稿</Pill><Pill tone="accent">制作中</Pill><Pill tone="warning">等你确认</Pill><Pill tone="positive">已发布</Pill><Pill tone="negative">失败</Pill>
            <Badge tone="primary">主要</Badge><Badge tone="destructive">删除</Badge>
          </div>
          <div className="mt-4 flex items-center gap-3">
            <Avatar name="豆豆妈" size={24} /><Avatar name="Lynn在滨江" /><Avatar name="麦田小作" size={40} /><Avatar name="坏图" src="/nope.png" size={40} /><Avatar name={null} size={48} />
          </div>
          <div className="mt-4 divide-y divide-mist">
            <KV label="订单号">MK20261203053400012345</KV>
            <KV label="金额"><span className="font-semibold">¥199.00</span></KV>
            <KV label="备注">这是一段比较长的备注文字，用来看看换行以后是不是还靠右、是不是会把左边的名字挤没。</KV>
          </div>
        </Card>
        <ListGroup>
          <ListItem to="/settings" icon={<Bell className="h-5 w-5" />} title="消息通知" desc="有内容等你确认时提醒你" value="已开启" />
          <ListItem onClick={() => {}} icon={<CreditCard className="h-5 w-5" />} title="套餐与用量" value="试用" />
          <ListItem icon={<Compass className="h-5 w-5" />} title="只读的一行" desc="不能点" value="12" />
          <ListItem onClick={() => {}} danger icon={<Trash2 className="h-5 w-5" />} title="删除这个账号" chevron={false} />
        </ListGroup>
      </div>

      <div className="grid gap-5 lg:grid-cols-2" id="g-charts">
        <section className="card p-5 lg:p-6">
          <SectionTitle>柱状图</SectionTitle>
          <DailyBarChart data={days.map((day, i) => ({ day, value: [0, 0, 1, 3, 2, 0, 5, 8, 4, 0, 1, 12, 9, 15][i] }))} />
        </section>
        <section className="card p-5 lg:p-6">
          <SectionTitle>折线图</SectionTitle>
          <TrendLineChart
            data={days.slice(7).map((day, i) => ({ day, leads: [2, 5, 3, 8, 6, 9, 12][i], sent: [1, 2, 2, 5, 4, 6, 7][i], replies: [0, 3, 1, 2, 4, 1, 5][i] }))}
            series={[
              { key: 'leads', label: '新客人', color: CHART_COLORS.brand },
              { key: 'sent', label: '已回复', color: CHART_COLORS.soft },
              { key: 'replies', label: '等你确认', color: CHART_COLORS.sun },
            ]}
          />
        </section>
        <section className="card flex flex-wrap items-start gap-4 p-5 lg:p-6">
          <QR value="https://example.com/register?invite=MT7Q2K" size={160} />
          <QR value={'x'.repeat(8000)} size={160} />
        </section>
      </div>
    </div>
  )
}
