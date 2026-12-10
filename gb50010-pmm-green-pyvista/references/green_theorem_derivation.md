# 格林公式解析积分与 3D PMM 射线 D/C 验算原理

## 1. Gmsh 半边抵消提取严格有向边界

对同一材质区域内的全部 2D 三角形统一规范为逆时针（CCW）绕向，汇总全部有向半边 $(a \to b)$ 并抵消反向对 $(a \to b)/(b \to a)$。剩余有向边集自动形成**外轮廓 CCW、所有内孔洞 CW** 的闭合边界。

## 2. 正交旋转与免多边形重建的水平带裁剪

保定向变换（雅可比行列式为 $+1$）：
$$u = x \sin\theta - y \cos\theta, \qquad v = x \cos\theta + y \sin\theta$$
平截面应变 $\varepsilon(v) = \phi(v - v_0)$，由格林公式：
$$N_c = \oint_{\partial D} u \sigma_c(v)\, dv, \quad M_{c,u} = \oint_{\partial D} u v \sigma_c(v)\, dv, \quad M_{c,v} = \oint_{\partial D} \frac{1}{2} u^2 \sigma_c(v)\, dv$$
因积分微元仅含 $dv$，水平分界线 $v = \text{const}$ 贡献恒为零，只需将每条原始有向线段截断到上升段 $[v_a, v_b]$ 与平台段 $[v_b, +\infty)$ 累加闭式积分即可。

## 3. C55–C80 非整数 $n$ 闭式解与高斯稳定保护

在上升段 $[v_a, v_b]$，令 $L = \varepsilon_0/\phi$、$t = (v_b - v)/L \in [0, 1]$，沿线段 $u(t) = A + Bt$，基积分：
$$I_k = \int_{t_1}^{t_2} t^{n+k}\, dt = \frac{t_2^{n+k+1} - t_1^{n+k+1}}{n+k+1}, \qquad k = 0, 1, 2$$
对任意实数 $n > 0$ 严格成立。当 $|t_2 - t_1| < 10^{-4}$ 时自动回退 4 点 Gauss-Legendre 积分，消除 $0/0$ 有效数字相消。

## 4. 3D 射线求交 D/C 验算

- **`radial_3d`**：从包络面内部 $N=0$ 轴心点 $O_0$ 向荷载点 $D = (M_{xd}, M_{yd}, N_d)$ 发射射线，通过向量化 Möller–Trumbore 算法与三角化包络面求交得 $t^*$，则 $\text{D/C} = 1/t^*$。
- **`constant_N`**：在定轴力平面 $z = N_d$ 内由轴心参考点向 $D$ 发射水平射线，计算定轴力弯矩承载力比。
