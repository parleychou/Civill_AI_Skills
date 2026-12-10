# GB/T 50010-2010（2024年版）正截面承载力计算本构说明

## 1. 混凝土单轴受压本构（§6.2.1）

不考虑混凝土抗拉强度（$\varepsilon \le 0 \implies \sigma_c = 0$），约定**受压为正、受拉为负**：

$$\sigma_c(\varepsilon) = \begin{cases} f_c \left[ 1 - \left( 1 - \dfrac{\varepsilon}{\varepsilon_0} \right)^n \right], & 0 \lt \varepsilon \le \varepsilon_0 \\ f_c, & \varepsilon_0 \lt \varepsilon \le \varepsilon_{cu} \end{cases}$$

其中（$f_{cu,k}$ 单位 MPa）：
- $n = \min\!\left(2.0,\; 2 - \frac{1}{60}(f_{cu,k} - 50)\right)$
- $\varepsilon_0 = \max\!\left(0.002,\; 0.002 + 0.5(f_{cu,k} - 50)\times 10^{-5}\right)$
- $\varepsilon_{cu} = \min\!\left(0.0033,\; 0.0033 - (f_{cu,k} - 50)\times 10^{-5}\right)$

## 2. 纵向钢筋本构

- 理想弹塑性：$\sigma_{si} = \operatorname{clip}(E_s \varepsilon_{si},\; -f_y,\; f_y')$
- 受拉极限应变：$\varepsilon_{s,\min} \ge -0.01$
- 受压钢筋扣除混凝土面积：$\varepsilon_{si} > 0$ 时净轴力取 $(\sigma_{si} - \sigma_c(\varepsilon_{si})) A_{si}$。

## 3. 三枢纽点（Pivot C $\to$ B $\to$ A）连续参数化

对任意中和轴法向角 $\theta$（指向受压区递增方向），记受压侧混凝土最外缘为 $v_{\max}$、受拉侧混凝土最外缘为 $v_{\min,c}$、最远纵筋为 $v_{\min,s}$：

1. **阶段 1（$\lambda \in [0, 1]$，Pivot C 全截面受压）**：绕 $(v_C, \varepsilon_0)$ 旋转，$v_C = v_{\max} - (1 - \varepsilon_0/\varepsilon_{cu})(v_{\max} - v_{\min,c})$。
2. **阶段 2（$\lambda \in [1, 2]$，Pivot B 混凝土压碎）**：固定 $(v_{\max}, \varepsilon_{cu})$，最远纵筋应变降至 $-0.01$。
3. **阶段 3（$\lambda \in [2, 3]$，Pivot A 纵筋拉断）**：固定 $(v_{\min,s}, -0.01)$，受压边缘应变降至 $-0.01$。

## 4. 工程设计调整开关

- `gamma_RE`：抗震承载力调整系数（正截面承载力整体除以 $\gamma_{RE}$）。
- `axial_cap_factor`：轴心受压平顶截断系数（如 $0.9\varphi$）。
- `use_plastic_centroid`：弯矩参考点可选混凝土几何形心（默认，符合附录 E）或塑性形心。
