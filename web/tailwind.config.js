/**
 * 视觉体系：晴空蓝（见项目根目录的 DESIGN.md）。
 * 颜色各管一件事：
 *   brand 品牌蓝 = 主操作、团队在干活
 *   sun   暖橙   = 轮到你拍板（全站只有这一个意思）
 *   ok    绿     = 已完成、已发出
 *   danger 红    = 出错、删除这类不可撤销的操作
 *   navy / mist / ground = 文字、分割线、底色
 */
/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  // 科技元素的全局类（DESIGN.md 第 11 节，定义在 src/styles/index.css 的 components 层）。
  // 写进 safelist：哪怕类名是拼出来的、或者暂时还没有页面用到，也不会被 Tailwind 当成没用的样式丢掉。
  safelist: ['tech-grid', 'tech-dots', 'tech-glow', 'tech-beam', 'tech-scan', 'tech-panel', 'tech-mono', 'tech-pulse', 'is-live'],
  theme: {
    extend: {
      colors: {
        brand: { DEFAULT: '#1f5eff', deep: '#1647d6', ink: '#0b2f9e', tint: '#e4ecff', wash: '#f2f6ff' },
        // 文字：navy 正文和标题；navy-2 次要文字；navy-3 说明、占位（白底和浅底上都过 4.5:1）
        navy: { DEFAULT: '#0e1a33', 2: '#4a5873', 3: '#5f6d88', hover: '#1b2a4d' },
        // 线：mist 分割线和卡片描边；mist-2 轮廓按钮的边；mist-3 输入框的边（过 3:1）
        mist: { DEFAULT: '#e3eaf6', 2: '#c9d5ea', 3: '#7b8cab' },
        // 底：ground 应用底色；ground-2 悬停、骨架、灰色标签
        ground: { DEFAULT: '#f4f7fd', 2: '#e9eef8' },
        // sun 只用于小圆点和图标；sun-strong 是白字能压住的实底；文字用 sun-deep
        sun: { DEFAULT: '#ff7a1a', strong: '#cc4a08', deep: '#b34700', tint: '#fff0e3', wash: '#fff8f1' },
        // ok 只用于图标；文字用 ok-deep
        ok: { DEFAULT: '#12a150', deep: '#0b6e3a', tint: '#dcf5e6', wash: '#f0fbf4' },
        danger: { DEFAULT: '#d92d20', deep: '#b42318', tint: '#fee4e2', wash: '#fef3f2' },

      },
      opacity: { 8: '0.08', 12: '0.12' },
      fontFamily: {
        sans: [
          '-apple-system',
          'BlinkMacSystemFont',
          '"PingFang SC"',
          '"HarmonyOS Sans SC"',
          '"Microsoft YaHei"',
          '"Noto Sans SC Variable"',
          'system-ui',
          'sans-serif',
        ],
        display: [
          '"Archivo Variable"',
          '"Noto Sans SC Variable"',
          '"PingFang SC"',
          '"HarmonyOS Sans SC"',
          '"Microsoft YaHei"',
          'sans-serif',
        ],
        num: ['"Archivo Variable"', '-apple-system', '"PingFang SC"', '"Microsoft YaHei"', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'],
      },
      // 投影都带一点蓝调、带偏移。用了投影的地方不再叠描边
      boxShadow: {
        sm: '0 1px 2px rgb(14 26 51 / 0.06)',
        md: '0 8px 20px -8px rgb(14 26 51 / 0.16)',
        lg: '0 24px 56px -20px rgb(14 26 51 / 0.30), 0 6px 16px -8px rgb(14 26 51 / 0.10)',
        // 卡片：贴在底色上的白卡片
        card: '0 1px 2px rgb(14 26 51 / 0.04), 0 8px 24px -16px rgb(14 26 51 / 0.16)',
        'float-sm': '0 2px 8px -2px rgb(14 26 51 / 0.12)',
        float: '0 12px 32px -14px rgb(14 26 51 / 0.22), 0 2px 6px -2px rgb(14 26 51 / 0.06)',
        'float-lg': '0 28px 60px -24px rgb(31 94 255 / 0.34), 0 8px 20px -10px rgb(14 26 51 / 0.14)',
        // 弹窗、抽屉、下拉菜单
        pop: '0 24px 56px -20px rgb(14 26 51 / 0.30), 0 6px 16px -8px rgb(14 26 51 / 0.10)',
        // 主按钮
        cta: '0 8px 18px -8px rgb(31 94 255 / 0.60)',
      },
      zIndex: { sticky: '10', tabbar: '20', float: '40', modal: '50', toast: '60' },
      transitionTimingFunction: {
        out: 'cubic-bezier(0.16, 1, 0.3, 1)',
      },
      keyframes: {
        'fade-in': { from: { opacity: '0' }, to: { opacity: '1' } },
        'slide-up': { from: { transform: 'translateY(12px)', opacity: '0' }, to: { transform: 'translateY(0)', opacity: '1' } },
        'page-in': { from: { transform: 'translateY(6px)', opacity: '0' }, to: { transform: 'translateY(0)', opacity: '1' } },
        'caret-blink': { '0%, 55%': { opacity: '1' }, '56%, 100%': { opacity: '0' } },
        // 弹窗：从略小处长出来；抽屉：从右边滑进来；手机底部弹层：从下面升起
        'pop-in': { from: { transform: 'translateY(8px) scale(0.97)', opacity: '0' }, to: { transform: 'translateY(0) scale(1)', opacity: '1' } },
        'drawer-in': { from: { transform: 'translateX(28px)', opacity: '0' }, to: { transform: 'translateX(0)', opacity: '1' } },
        'sheet-up': { from: { transform: 'translateY(100%)' }, to: { transform: 'translateY(0)' } },
        // 定位卡升起（官网唯一的入场动作）；手机样机里的成品切换
        'sky-rise': {
          from: { transform: 'translateY(22px) scale(0.975)', opacity: '0', filter: 'blur(8px)' },
          to: { transform: 'translateY(0) scale(1)', opacity: '1', filter: 'blur(0)' },
        },
        'sky-swap': {
          from: { transform: 'translateY(10px)', opacity: '0' },
          to: { transform: 'translateY(0)', opacity: '1' },
        },
      },
      animation: {
        'fade-in': 'fade-in 150ms ease-out',
        'slide-up': 'slide-up 220ms cubic-bezier(0.16, 1, 0.3, 1)',
        'page-in': 'page-in 320ms cubic-bezier(0.16, 1, 0.3, 1)',
        'caret-blink': 'caret-blink 1s steps(1) infinite',
        'pop-in': 'pop-in 200ms cubic-bezier(0.16, 1, 0.3, 1)',
        'drawer-in': 'drawer-in 260ms cubic-bezier(0.16, 1, 0.3, 1)',
        'sheet-up': 'sheet-up 280ms cubic-bezier(0.16, 1, 0.3, 1)',
        'sky-rise': 'sky-rise 620ms cubic-bezier(0.16, 1, 0.3, 1) both',
        'sky-swap': 'sky-swap 360ms cubic-bezier(0.16, 1, 0.3, 1) both',
      },
    },
  },
  plugins: [],
}
