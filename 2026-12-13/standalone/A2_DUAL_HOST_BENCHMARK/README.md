# A2 双机测试报告 ｜ master 与 A5_standalone

两版在独立和融合部署下的同机、跨机拷贝均通过逐字节校验（12/12）。8 卡性能测试在 **AICPU 提交、`--transfer-size 64K`** 下跑完全部 19 档（12/12）。默认批量的 Host 提交在首档预热时遇到 RDMA 发送队列背压，未产生有效带宽。[失败证据](#默认批量为何没有结果) · [复现步骤](#复现步骤) · [原始输出](#benchmark-原始输出)

## 256 B 至 64 MiB 全量带宽

每格为 **master → A5_standalone**，单位 GB/s，精度与 mfcli 输出一致。每台使用 0–7 卡，跨机列取 .150 汇总值。共 190 行 × 3 种拓扑，合计 570 对、1,140 个带宽值。每组只扫一次。

`D` 表示 Device，`H` 表示 Host，`r` 表示对端。独立部署支持 D2rH 和 rH2D，融合部署支持 8 个方向。比较部署模式时看同一块大小下的两个共有方向。块大小沿用 mfcli 的 K、M 标记，分别表示 KiB、MiB。

| 块大小 | 方向 | 部署 | .150 同机 | .143 同机 | 双机 |
| ---: | --- | --- | ---: | ---: | ---: |
| 256B | D2rH | 独立 | 0.318 → 0.327 | 0.331 → 0.334 | 0.313 → 0.311 |
| 256B | D2rH | 融合 | 0.332 → 0.323 | 0.331 → 0.335 | 0.317 → 0.312 |
| 256B | rH2D | 独立 | 0.052 → 0.330 | 0.056 → 0.338 | 0.060 → 0.279 |
| 256B | rH2D | 融合 | 0.060 → 0.319 | 0.063 → 0.325 | 0.052 → 0.292 |
| 256B | D2rD | 融合 | 0.327 → 0.330 | 0.339 → 0.339 | 0.321 → 0.323 |
| 256B | H2rD | 融合 | 0.339 → 0.340 | 0.345 → 0.344 | 0.326 → 0.328 |
| 256B | H2rH | 融合 | 0.332 → 0.334 | 0.337 → 0.335 | 0.319 → 0.325 |
| 256B | rD2D | 融合 | 0.056 → 0.315 | 0.063 → 0.316 | 0.054 → 0.291 |
| 256B | rD2H | 融合 | 0.218 → 0.318 | 0.232 → 0.325 | 0.230 → 0.292 |
| 256B | rH2H | 融合 | 0.219 → 0.321 | 0.231 → 0.325 | 0.229 → 0.291 |
| 512B | D2rH | 独立 | 0.447 → 0.467 | 0.470 → 0.478 | 0.437 → 0.437 |
| 512B | D2rH | 融合 | 0.477 → 0.475 | 0.460 → 0.475 | 0.445 → 0.445 |
| 512B | rH2D | 独立 | 0.098 → 0.474 | 0.104 → 0.474 | 0.114 → 0.382 |
| 512B | rH2D | 融合 | 0.109 → 0.444 | 0.114 → 0.444 | 0.107 → 0.402 |
| 512B | D2rD | 融合 | 0.481 → 0.479 | 0.475 → 0.491 | 0.451 → 0.444 |
| 512B | H2rD | 融合 | 0.482 → 0.482 | 0.484 → 0.483 | 0.437 → 0.436 |
| 512B | H2rH | 融合 | 0.474 → 0.483 | 0.482 → 0.477 | 0.446 → 0.452 |
| 512B | rD2D | 融合 | 0.111 → 0.441 | 0.114 → 0.451 | 0.096 → 0.402 |
| 512B | rD2H | 融合 | 0.325 → 0.444 | 0.342 → 0.447 | 0.303 → 0.402 |
| 512B | rH2H | 融合 | 0.326 → 0.441 | 0.333 → 0.449 | 0.321 → 0.387 |
| 1K | D2rH | 独立 | 0.580 → 0.599 | 0.585 → 0.598 | 0.547 → 0.548 |
| 1K | D2rH | 融合 | 0.581 → 0.595 | 0.599 → 0.593 | 0.551 → 0.548 |
| 1K | rH2D | 独立 | 0.172 → 0.593 | 0.181 → 0.597 | 0.178 → 0.464 |
| 1K | rH2D | 融合 | 0.181 → 0.546 | 0.191 → 0.557 | 0.188 → 0.487 |
| 1K | D2rD | 融合 | 0.607 → 0.604 | 0.616 → 0.605 | 0.567 → 0.555 |
| 1K | H2rD | 融合 | 0.600 → 0.599 | 0.612 → 0.604 | 0.555 → 0.546 |
| 1K | H2rH | 融合 | 0.604 → 0.600 | 0.606 → 0.601 | 0.556 → 0.562 |
| 1K | rD2D | 融合 | 0.188 → 0.550 | 0.178 → 0.566 | 0.166 → 0.488 |
| 1K | rD2H | 融合 | 0.429 → 0.559 | 0.443 → 0.558 | 0.377 → 0.487 |
| 1K | rH2H | 融合 | 0.433 → 0.545 | 0.415 → 0.560 | 0.409 → 0.473 |
| 2K | D2rH | 独立 | 0.672 → 0.685 | 0.662 → 0.695 | 0.616 → 0.614 |
| 2K | D2rH | 融合 | 0.693 → 0.665 | 0.692 → 0.672 | 0.632 → 0.615 |
| 2K | rH2D | 独立 | 0.264 → 0.672 | 0.282 → 0.681 | 0.267 → 0.486 |
| 2K | rH2D | 融合 | 0.278 → 0.616 | 0.293 → 0.623 | 0.267 → 0.532 |
| 2K | D2rD | 融合 | 0.692 → 0.682 | 0.684 → 0.696 | 0.582 → 0.627 |
| 2K | H2rD | 融合 | 0.686 → 0.681 | 0.696 → 0.689 | 0.624 → 0.616 |
| 2K | H2rH | 融合 | 0.690 → 0.682 | 0.689 → 0.682 | 0.632 → 0.619 |
| 2K | rD2D | 融合 | 0.282 → 0.552 | 0.298 → 0.630 | 0.258 → 0.532 |
| 2K | rD2H | 融合 | 0.523 → 0.622 | 0.529 → 0.628 | 0.447 → 0.524 |
| 2K | rH2H | 融合 | 0.519 → 0.622 | 0.532 → 0.636 | 0.485 → 0.523 |
| 4K | D2rH | 独立 | 0.731 → 0.751 | 0.746 → 0.779 | 0.663 → 0.667 |
| 4K | D2rH | 融合 | 0.726 → 0.709 | 0.722 → 0.724 | 0.677 → 0.660 |
| 4K | rH2D | 独立 | 0.374 → 0.734 | 0.388 → 0.739 | 0.351 → 0.530 |
| 4K | rH2D | 融合 | 0.376 → 0.650 | 0.399 → 0.663 | 0.348 → 0.564 |
| 4K | D2rD | 融合 | 0.742 → 0.733 | 0.739 → 0.743 | 0.670 → 0.667 |
| 4K | H2rD | 融合 | 0.734 → 0.738 | 0.744 → 0.719 | 0.670 → 0.633 |
| 4K | H2rH | 融合 | 0.742 → 0.730 | 0.739 → 0.735 | 0.673 → 0.664 |
| 4K | rD2D | 融合 | 0.378 → 0.631 | 0.401 → 0.664 | 0.367 → 0.559 |
| 4K | rD2H | 融合 | 0.597 → 0.666 | 0.601 → 0.673 | 0.491 → 0.565 |
| 4K | rH2H | 融合 | 0.600 → 0.665 | 0.598 → 0.680 | 0.537 → 0.553 |
| 8K | D2rH | 独立 | 0.766 → 0.798 | 0.804 → 0.806 | 0.695 → 0.678 |
| 8K | D2rH | 融合 | 0.786 → 0.759 | 0.764 → 0.754 | 0.708 → 0.703 |
| 8K | rH2D | 独立 | 0.461 → 0.774 | 0.474 → 0.801 | 0.418 → 0.549 |
| 8K | rH2D | 融合 | 0.463 → 0.689 | 0.484 → 0.691 | 0.416 → 0.579 |
| 8K | D2rD | 融合 | 0.782 → 0.768 | 0.779 → 0.739 | 0.702 → 0.687 |
| 8K | H2rD | 融合 | 0.727 → 0.768 | 0.781 → 0.770 | 0.706 → 0.650 |
| 8K | H2rH | 融合 | 0.768 → 0.770 | 0.763 → 0.767 | 0.712 → 0.704 |
| 8K | rD2D | 融合 | 0.450 → 0.687 | 0.489 → 0.693 | 0.430 → 0.579 |
| 8K | rD2H | 融合 | 0.640 → 0.691 | 0.632 → 0.702 | 0.522 → 0.585 |
| 8K | rH2H | 融合 | 0.639 → 0.686 | 0.636 → 0.708 | 0.575 → 0.565 |
| 16K | D2rH | 独立 | 0.735 → 0.820 | 0.796 → 0.806 | 0.699 → 0.706 |
| 16K | D2rH | 融合 | 0.802 → 0.795 | 0.763 → 0.737 | 0.721 → 0.728 |
| 16K | rH2D | 独立 | 0.511 → 0.801 | 0.468 → 0.786 | 0.451 → 0.541 |
| 16K | rH2D | 融合 | 0.516 → 0.690 | 0.527 → 0.689 | 0.441 → 0.584 |
| 16K | D2rD | 融合 | 0.793 → 0.787 | 0.786 → 0.804 | 0.718 → 0.737 |
| 16K | H2rD | 融合 | 0.785 → 0.790 | 0.777 → 0.759 | 0.719 → 0.701 |
| 16K | H2rH | 融合 | 0.790 → 0.782 | 0.765 → 0.791 | 0.717 → 0.726 |
| 16K | rD2D | 融合 | 0.504 → 0.706 | 0.516 → 0.683 | 0.453 → 0.589 |
| 16K | rD2H | 融合 | 0.664 → 0.710 | 0.657 → 0.713 | 0.538 → 0.597 |
| 16K | rH2H | 融合 | 0.656 → 0.697 | 0.654 → 0.715 | 0.582 → 0.583 |
| 32K | D2rH | 独立 | 0.804 → 0.832 | 0.831 → 0.837 | 0.703 → 0.716 |
| 32K | D2rH | 融合 | 0.810 → 0.791 | 0.790 → 0.800 | 0.730 → 0.741 |
| 32K | rH2D | 独立 | 0.766 → 0.809 | 0.824 → 0.829 | 0.571 → 0.560 |
| 32K | rH2D | 融合 | 0.709 → 0.697 | 0.719 → 0.711 | 0.586 → 0.585 |
| 32K | D2rD | 融合 | 0.802 → 0.724 | 0.800 → 0.797 | 0.728 → 0.737 |
| 32K | H2rD | 融合 | 0.801 → 0.796 | 0.772 → 0.796 | 0.729 → 0.673 |
| 32K | H2rH | 融合 | 0.800 → 0.798 | 0.790 → 0.802 | 0.731 → 0.700 |
| 32K | rD2D | 融合 | 0.708 → 0.694 | 0.736 → 0.716 | 0.589 → 0.595 |
| 32K | rD2H | 融合 | 0.738 → 0.719 | 0.740 → 0.711 | 0.589 → 0.599 |
| 32K | rH2H | 融合 | 0.722 → 0.705 | 0.716 → 0.728 | 0.594 → 0.587 |
| 64K | D2rH | 独立 | 0.810 → 0.841 | 0.822 → 0.834 | 0.716 → 0.733 |
| 64K | D2rH | 融合 | 0.816 → 0.782 | 0.798 → 0.806 | 0.729 → 0.749 |
| 64K | rH2D | 独立 | 0.811 → 0.836 | 0.847 → 0.839 | 0.636 → 0.635 |
| 64K | rH2D | 融合 | 0.769 → 0.756 | 0.737 → 0.759 | 0.634 → 0.684 |
| 64K | D2rD | 融合 | 0.802 → 0.808 | 0.810 → 0.820 | 0.733 → 0.715 |
| 64K | H2rD | 融合 | 0.805 → 0.798 | 0.806 → 0.810 | 0.739 → 0.707 |
| 64K | H2rH | 融合 | 0.804 → 0.798 | 0.802 → 0.813 | 0.748 → 0.698 |
| 64K | rD2D | 融合 | 0.758 → 0.756 | 0.788 → 0.776 | 0.646 → 0.662 |
| 64K | rD2H | 融合 | 0.746 → 0.762 | 0.795 → 0.791 | 0.671 → 0.670 |
| 64K | rH2H | 融合 | 0.751 → 0.761 | 0.778 → 0.773 | 0.679 → 0.663 |
| 128K | D2rH | 独立 | 1.578 → 1.639 | 1.638 → 1.641 | 1.404 → 1.415 |
| 128K | D2rH | 融合 | 1.584 → 1.566 | 1.538 → 1.574 | 1.416 → 1.445 |
| 128K | rH2D | 独立 | 1.571 → 1.611 | 1.592 → 1.638 | 1.261 → 1.236 |
| 128K | rH2D | 融合 | 1.483 → 1.454 | 1.495 → 1.481 | 1.257 → 1.302 |
| 128K | D2rD | 融合 | 1.515 → 1.563 | 1.569 → 1.575 | 1.421 → 1.448 |
| 128K | H2rD | 融合 | 1.552 → 1.549 | 1.531 → 1.552 | 1.431 → 1.266 |
| 128K | H2rH | 融合 | 1.568 → 1.548 | 1.541 → 1.570 | 1.432 → 1.264 |
| 128K | rD2D | 融合 | 1.483 → 1.455 | 1.535 → 1.486 | 1.271 → 1.297 |
| 128K | rD2H | 融合 | 1.524 → 1.481 | 1.538 → 1.511 | 1.301 → 1.315 |
| 128K | rH2H | 融合 | 1.494 → 1.485 | 1.500 → 1.519 | 1.293 → 1.261 |
| 256K | D2rH | 独立 | 2.997 → 3.065 | 3.054 → 3.074 | 2.651 → 2.630 |
| 256K | D2rH | 融合 | 2.983 → 2.897 | 2.928 → 2.958 | 2.677 → 2.708 |
| 256K | rH2D | 独立 | 2.943 → 2.995 | 2.966 → 3.046 | 2.376 → 2.360 |
| 256K | rH2D | 融合 | 2.797 → 2.770 | 2.829 → 2.780 | 2.446 → 2.462 |
| 256K | D2rD | 融合 | 2.945 → 2.864 | 2.830 → 2.978 | 2.698 → 2.742 |
| 256K | H2rD | 融合 | 2.862 → 2.911 | 2.757 → 2.888 | 2.706 → 2.252 |
| 256K | H2rH | 融合 | 2.851 → 2.887 | 2.885 → 2.928 | 2.690 → 2.347 |
| 256K | rD2D | 融合 | 2.782 → 2.748 | 2.850 → 2.815 | 2.445 → 2.468 |
| 256K | rD2H | 融合 | 2.849 → 2.760 | 2.875 → 2.839 | 2.488 → 2.396 |
| 256K | rH2H | 融合 | 2.759 → 2.742 | 2.840 → 2.872 | 2.415 → 2.436 |
| 512K | D2rH | 独立 | 5.325 → 5.470 | 4.974 → 5.315 | 4.691 → 4.752 |
| 512K | D2rH | 融合 | 5.249 → 4.941 | 5.215 → 5.265 | 4.859 → 4.880 |
| 512K | rH2D | 独立 | 5.091 → 5.229 | 5.272 → 5.318 | 4.329 → 4.257 |
| 512K | rH2D | 融合 | 4.873 → 4.983 | 5.050 → 4.974 | 4.404 → 4.473 |
| 512K | D2rD | 融合 | 5.247 → 4.944 | 5.280 → 5.276 | 4.852 → 4.791 |
| 512K | H2rD | 融合 | 4.916 → 5.189 | 4.772 → 4.894 | 4.786 → 3.481 |
| 512K | H2rH | 融合 | 4.872 → 5.141 | 5.066 → 5.219 | 4.736 → 3.973 |
| 512K | rD2D | 融合 | 4.998 → 4.866 | 5.182 → 5.024 | 4.376 → 4.526 |
| 512K | rD2H | 融合 | 4.957 → 4.625 | 5.141 → 5.069 | 4.391 → 4.411 |
| 512K | rH2H | 融合 | 4.857 → 4.741 | 5.017 → 5.057 | 4.265 → 4.311 |
| 1M | D2rH | 独立 | 8.723 → 8.982 | 7.809 → 8.322 | 7.729 → 7.791 |
| 1M | D2rH | 融合 | 8.299 → 8.015 | 8.505 → 8.454 | 7.965 → 7.611 |
| 1M | rH2D | 独立 | 8.501 → 8.710 | 8.328 → 8.334 | 7.282 → 7.259 |
| 1M | rH2D | 融合 | 7.495 → 7.955 | 8.284 → 8.176 | 7.285 → 7.434 |
| 1M | D2rD | 融合 | 8.639 → 8.366 | 8.655 → 8.733 | 8.051 → 8.119 |
| 1M | H2rD | 融合 | 7.669 → 8.536 | 7.438 → 8.386 | 7.629 → 5.345 |
| 1M | H2rH | 融合 | 7.466 → 8.055 | 7.797 → 8.207 | 7.594 → 6.537 |
| 1M | rD2D | 融合 | 8.275 → 8.299 | 8.458 → 8.336 | 7.580 → 7.554 |
| 1M | rD2H | 融合 | 7.839 → 6.913 | 8.388 → 8.286 | 7.468 → 7.460 |
| 1M | rH2H | 融合 | 6.718 → 6.298 | 8.133 → 8.133 | 7.254 → 7.177 |
| 2M | D2rH | 独立 | 12.607 → 12.798 | 11.376 → 11.720 | 11.228 → 11.242 |
| 2M | D2rH | 融合 | 11.219 → 10.043 | 12.150 → 12.084 | 11.320 → 11.036 |
| 2M | rH2D | 独立 | 12.239 → 12.791 | 11.914 → 12.024 | 11.067 → 11.061 |
| 2M | rH2D | 融合 | 10.830 → 12.198 | 11.733 → 11.890 | 10.768 → 10.774 |
| 2M | D2rD | 融合 | 12.788 → 12.454 | 12.838 → 12.749 | 12.246 → 12.152 |
| 2M | H2rD | 融合 | 10.318 → 12.630 | 10.634 → 12.112 | 11.369 → 8.046 |
| 2M | H2rH | 融合 | 9.442 → 8.244 | 10.128 → 11.728 | 10.757 → 10.974 |
| 2M | rD2D | 融合 | 12.285 → 12.356 | 12.600 → 12.364 | 11.425 → 11.601 |
| 2M | rD2H | 融合 | 10.458 → 8.690 | 12.081 → 11.920 | 11.054 → 10.700 |
| 2M | rH2H | 融合 | 9.128 → 8.098 | 11.462 → 11.707 | 10.555 → 10.001 |
| 4M | D2rH | 独立 | 16.093 → 16.228 | 13.896 → 14.056 | 14.293 → 14.090 |
| 4M | D2rH | 融合 | 12.932 → 10.295 | 15.352 → 15.229 | 14.464 → 13.793 |
| 4M | rH2D | 独立 | 16.500 → 16.508 | 14.978 → 15.023 | 14.663 → 14.701 |
| 4M | rH2D | 融合 | 12.576 → 16.329 | 15.426 → 15.312 | 13.489 → 14.019 |
| 4M | D2rD | 融合 | 16.642 → 16.596 | 16.756 → 16.844 | 16.210 → 16.098 |
| 4M | H2rD | 融合 | 12.400 → 16.508 | 13.466 → 15.478 | 14.331 → 12.047 |
| 4M | H2rH | 融合 | 10.219 → 9.239 | 11.840 → 14.581 | 13.626 → 10.233 |
| 4M | rD2D | 融合 | 16.421 → 16.298 | 16.400 → 16.222 | 15.568 → 15.696 |
| 4M | rD2H | 融合 | 12.590 → 9.507 | 15.442 → 15.322 | 14.239 → 13.523 |
| 4M | rH2H | 融合 | 10.413 → 8.926 | 14.533 → 14.735 | 13.016 → 12.647 |
| 8M | D2rH | 独立 | 18.760 → 19.045 | 15.565 → 15.672 | 16.105 → 16.212 |
| 8M | D2rH | 融合 | 14.105 → 10.461 | 17.555 → 17.845 | 16.787 → 15.848 |
| 8M | rH2D | 独立 | 19.560 → 19.567 | 17.384 → 17.323 | 17.863 → 17.719 |
| 8M | rH2D | 融合 | 14.018 → 19.568 | 18.034 → 17.845 | 15.454 → 16.244 |
| 8M | D2rD | 融合 | 19.819 → 19.664 | 19.652 → 19.910 | 19.571 → 19.345 |
| 8M | H2rD | 融合 | 14.220 → 19.701 | 16.045 → 18.175 | 16.185 → 13.733 |
| 8M | H2rH | 融合 | 10.783 → 9.334 | 12.751 → 16.588 | 15.291 → 11.469 |
| 8M | rD2D | 融合 | 19.645 → 19.598 | 19.699 → 19.575 | 19.063 → 19.041 |
| 8M | rD2H | 融合 | 14.197 → 10.236 | 17.899 → 17.806 | 16.516 → 15.414 |
| 8M | rH2H | 融合 | 10.673 → 9.177 | 16.515 → 16.840 | 14.975 → 14.058 |
| 16M | D2rH | 独立 | 20.217 → 20.594 | 16.419 → 16.489 | 17.193 → 17.130 |
| 16M | D2rH | 融合 | 14.927 → 10.499 | 19.292 → 19.332 | 18.482 → 17.054 |
| 16M | rH2D | 独立 | 21.310 → 21.348 | 18.860 → 18.979 | 19.824 → 19.733 |
| 16M | rH2D | 融合 | 14.823 → 21.703 | 19.681 → 19.589 | 16.555 → 17.614 |
| 16M | D2rD | 融合 | 21.909 → 21.697 | 21.807 → 21.869 | 21.731 → 21.630 |
| 16M | H2rD | 融合 | 14.864 → 21.827 | 20.006 → 19.878 | 16.660 → 17.074 |
| 16M | H2rH | 融合 | 10.876 → 9.351 | 12.994 → 18.231 | 16.279 → 15.259 |
| 16M | rD2D | 融合 | 21.797 → 21.770 | 21.807 → 21.775 | 21.445 → 21.472 |
| 16M | rD2H | 融合 | 14.953 → 10.471 | 19.309 → 19.321 | 17.964 → 16.819 |
| 16M | rH2H | 融合 | 10.835 → 9.404 | 17.833 → 18.224 | 15.915 → 15.017 |
| 32M | D2rH | 独立 | 20.952 → 21.527 | 16.812 → 16.854 | 17.835 → 17.798 |
| 32M | D2rH | 融合 | 15.411 → 10.644 | 20.081 → 20.260 | 19.268 → 17.770 |
| 32M | rH2D | 独立 | 22.351 → 22.439 | 19.884 → 19.885 | 20.991 → 21.010 |
| 32M | rH2D | 融合 | 15.359 → 22.980 | 20.663 → 20.613 | 17.128 → 18.404 |
| 32M | D2rD | 融合 | 23.133 → 23.031 | 23.097 → 23.075 | 23.001 → 23.033 |
| 32M | H2rD | 融合 | 15.463 → 23.059 | 20.971 → 20.705 | 17.521 → 18.068 |
| 32M | H2rH | 融合 | 10.914 → 9.441 | 13.223 → 19.091 | 16.908 → 15.736 |
| 32M | rD2D | 融合 | 22.973 → 23.069 | 23.057 → 23.009 | 22.857 → 22.902 |
| 32M | rD2H | 融合 | 15.457 → 10.652 | 20.148 → 20.215 | 18.911 → 17.616 |
| 32M | rH2H | 融合 | 10.863 → 9.318 | 18.607 → 18.833 | 16.490 → 15.554 |
| 64M | D2rH | 独立 | 21.975 → 22.099 | 17.161 → 17.217 | 18.020 → 18.154 |
| 64M | D2rH | 融合 | 15.626 → 10.628 | 20.462 → 20.731 | 19.683 → 18.033 |
| 64M | rH2D | 独立 | 22.936 → 22.979 | 20.328 → 20.412 | 21.557 → 21.667 |
| 64M | rH2D | 融合 | 15.614 → 23.645 | 21.180 → 21.174 | 17.430 → 18.843 |
| 64M | D2rD | 融合 | 23.780 → 23.767 | 23.750 → 23.775 | 23.674 → 23.732 |
| 64M | H2rD | 融合 | 15.684 → 23.723 | 21.459 → 21.207 | 17.600 → 18.851 |
| 64M | H2rH | 融合 | 10.929 → 9.306 | 13.661 → 19.253 | 17.063 → 15.994 |
| 64M | rD2D | 融合 | 23.748 → 23.734 | 23.693 → 23.736 | 23.643 → 23.627 |
| 64M | rD2H | 融合 | 15.682 → 10.660 | 20.597 → 20.721 | 19.324 → 17.931 |
| 64M | rH2H | 融合 | 10.880 → 9.238 | 18.930 → 19.302 | 16.751 → 15.871 |

双机 64 MiB 时，独立部署 D2rH 和 rH2D 分别变化 +0.7% 和 +0.5%，融合部署分别为 −8.4% 和 +8.1%。两版基线不同，单次结果不能把变化归因于某一处代码。A2 使用 Device RDMA，本次未覆盖 A5 的 URMA 共享池路径。

## 默认批量为何没有结果

`--block-size` 控制单块大小。默认每批目标为 128 MiB，256 B 首档每批有 524,288 块。Host 提交时，两版在三种拓扑、两种部署下均在预热阶段退出（退出码 1）。独立部署 D2rH 的 `RaTypicalSendWr` 返回 328100，随后上层报 −1。融合部署 D2rD 的 `RaSendWrV2` 返回同一码。[源仓 FAQ §3.2.1](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/docs/zh/wiki/FAQ/FAQ.md#rdma-copy) 将其解释为 HCCP 发送队列已满，无法继续接收请求。两版都能复现，现有证据无法判定为分支引入的回归。

仅改用 AICPU 时，master 独立部署的两次同机试跑仍在传输，约 8 分钟后人工停止（退出码 143）。上表同时使用 AICPU 和 64 KiB 目标批量，256 B 时每批 256 块，64 KiB 及以上每批 1 块。两项参数同时变化，无法单独判断哪项足以消除首轮错误。

## 复现步骤

测试开始于 2026-12-13（UTC+8），两台物理主机为 `192.168.41.150` 和 `192.168.41.143`，各 8 张 Ascend 910B3。对照为源仓 `master@c4e25b5aa27ce6da84d439358714effcef575de8` 和当前 `A5_standalone@144ae37232e8911121a78180a4d90bea8967dd1c`。`master` 比分支基线更新，结果反映两份实际提交的差异。两边使用相同的 `quay.io/ascend/vllm-ascend:v0.30.0` 镜像、驱动 `26.3.0.b071`、CANN `9.2.1`、Python `3.12.16` 和原生 Device RDMA。功能验证和性能首轮固定为 Host 提交，性能复测使用 AICPU 提交。

1. 在两台主机分别为每个版本依次构建、安装、安装 A2 kernel，完成后再启动测试。

```bash
MF_BUILD_JOBS=6 bash script/build_and_pack_run.sh --build_mode RELEASE --build_python ON --xpu_type NPU
source "$VENV/bin/activate"
bash output/memfabric_hybrid-1.5.0_linux_aarch64.run --install-path="$INSTALL_PREFIX"
source "$INSTALL_PREFIX/memfabric_hybrid/set_env.sh"
mfcli kernel install --soc-version A2
```

2. 验证普通拷贝。两台各自同机、双机各用设备 0 和 1，分别运行独立和融合部署。复用 benchmark 的 rank 和内存池初始化，调用标量 `copy_data` 拷贝 64 KiB，batch 为 1，无预热，执行一次。写入后读回比较，读取后直接比较目标缓冲区，逐字节校验。两版共 12 组。

3. 运行全量性能测试。下列命令对应上表。两种部署分别取 `standalone` 和 `in_process`。同机使用回环地址，跨机两端 STORE_IP 均为 192.168.41.150，LOCAL_IP 取各自主机地址。复现默认批量 Host 提交时去掉 `--transfer-size 64K` 并将 `MF_HYBM_RDMA_USE_AICPU` 设为 0。

```bash
export MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1
export MF_HYBM_ENABLE_4K_PAGE=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128
export MEMFABRIC_PROVIDER_PORT="$((PORT + 7))"
mfcli benchmark --device 0-7 --direction all --block-size 256B:64M \
  --warmup-count 5 --copy-count 100 --transfer-size 64K --deployment-mode "$MODE" --protocol device_rdma \
  --ip "tcp://$STORE_IP:$PORT" --nic "tcp://$LOCAL_IP:$((PORT + 2))" --result "$JSON"
```

## Benchmark 原始输出

以下按进程折叠保留 34 份命令、环境、退出码及原始 stdout、stderr。双机两端分别记录，表中只计一次。标有 `bounded` 的记录对应完整扫点。

<details><summary>.150 · bounded-branch-in_process-cross · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://192.168.41.150:45270 --nic tcp://192.168.41.150:45272 --result /mf-test/artifacts/bounded-branch-in_process-cross/result.json 
````

environment

````text
2026-12-13T15:50:32Z
mode=in_process topology=cross ip=192.168.41.150 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:51:45Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rD, D2rH, H2rD, H2rH
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://192.168.41.150:45270
  Local NIC: tcp://192.168.41.150:45272
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:51:43 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 9
2026-12-13 15:51:43 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 7
2026-12-13 15:51:43 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 5
2026-12-13 15:51:43 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 3

+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| Block | D2rD(GB/s) | D2rH(GB/s) | H2rD(GB/s) | H2rH(GB/s) | rD2D(GB/s) | rH2D(GB/s) | rD2H(GB/s) | rH2H(GB/s) |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| 256B  | 0.323      | 0.312      | 0.328      | 0.325      | 0.291      | 0.292      | 0.292      | 0.291      |
| 512B  | 0.444      | 0.445      | 0.436      | 0.452      | 0.402      | 0.402      | 0.402      | 0.387      |
| 1K    | 0.555      | 0.548      | 0.546      | 0.562      | 0.488      | 0.487      | 0.487      | 0.473      |
| 2K    | 0.627      | 0.615      | 0.616      | 0.619      | 0.532      | 0.532      | 0.524      | 0.523      |
| 4K    | 0.667      | 0.660      | 0.633      | 0.664      | 0.559      | 0.564      | 0.565      | 0.553      |
| 8K    | 0.687      | 0.703      | 0.650      | 0.704      | 0.579      | 0.579      | 0.585      | 0.565      |
| 16K   | 0.737      | 0.728      | 0.701      | 0.726      | 0.589      | 0.584      | 0.597      | 0.583      |
| 32K   | 0.737      | 0.741      | 0.673      | 0.700      | 0.595      | 0.585      | 0.599      | 0.587      |
| 64K   | 0.715      | 0.749      | 0.707      | 0.698      | 0.662      | 0.684      | 0.670      | 0.663      |
| 128K  | 1.448      | 1.445      | 1.266      | 1.264      | 1.297      | 1.302      | 1.315      | 1.261      |
| 256K  | 2.742      | 2.708      | 2.252      | 2.347      | 2.468      | 2.462      | 2.396      | 2.436      |
| 512K  | 4.791      | 4.880      | 3.481      | 3.973      | 4.526      | 4.473      | 4.411      | 4.311      |
| 1M    | 8.119      | 7.611      | 5.345      | 6.537      | 7.554      | 7.434      | 7.460      | 7.177      |
| 2M    | 12.152     | 11.036     | 8.046      | 10.974     | 11.601     | 10.774     | 10.700     | 10.001     |
| 4M    | 16.098     | 13.793     | 12.047     | 10.233     | 15.696     | 14.019     | 13.523     | 12.647     |
| 8M    | 19.345     | 15.848     | 13.733     | 11.469     | 19.041     | 16.244     | 15.414     | 14.058     |
| 16M   | 21.630     | 17.054     | 17.074     | 15.259     | 21.472     | 17.614     | 16.819     | 15.017     |
| 32M   | 23.033     | 17.770     | 18.068     | 15.736     | 22.902     | 18.404     | 17.616     | 15.554     |
| 64M   | 23.732     | 18.033     | 18.851     | 15.994     | 23.627     | 18.843     | 17.931     | 15.871     |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
````

stderr

````text
[W1213 15:51:13.384096780 socket.cpp:207] [c10d] The hostname of the client socket cannot be retrieved. err=-3
[W1213 15:51:18.963579170 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:51:18.007724050 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:51:19.958089410 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:51:19.986903150 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:51:19.992106860 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:51:19.009899200 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:51:19.012444490 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:51:19.042955200 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.150 · bounded-branch-in_process-local · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://127.0.0.1:45230 --nic tcp://127.0.0.1:45232 --result /mf-test/artifacts/bounded-branch-in_process-local/result.json 
````

environment

````text
2026-12-13T15:44:58Z
mode=in_process topology=local ip=192.168.41.150 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:45:33Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rD, D2rH, H2rD, H2rH, rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://127.0.0.1:45230
  Local NIC: tcp://127.0.0.1:45232
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:45:32 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 4
2026-12-13 15:45:32 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 6
2026-12-13 15:45:32 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 3
2026-12-13 15:45:32 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 2

+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| Block | D2rD(GB/s) | D2rH(GB/s) | H2rD(GB/s) | H2rH(GB/s) | rD2D(GB/s) | rH2D(GB/s) | rD2H(GB/s) | rH2H(GB/s) |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| 256B  | 0.330      | 0.323      | 0.340      | 0.334      | 0.315      | 0.319      | 0.318      | 0.321      |
| 512B  | 0.479      | 0.475      | 0.482      | 0.483      | 0.441      | 0.444      | 0.444      | 0.441      |
| 1K    | 0.604      | 0.595      | 0.599      | 0.600      | 0.550      | 0.546      | 0.559      | 0.545      |
| 2K    | 0.682      | 0.665      | 0.681      | 0.682      | 0.552      | 0.616      | 0.622      | 0.622      |
| 4K    | 0.733      | 0.709      | 0.738      | 0.730      | 0.631      | 0.650      | 0.666      | 0.665      |
| 8K    | 0.768      | 0.759      | 0.768      | 0.770      | 0.687      | 0.689      | 0.691      | 0.686      |
| 16K   | 0.787      | 0.795      | 0.790      | 0.782      | 0.706      | 0.690      | 0.710      | 0.697      |
| 32K   | 0.724      | 0.791      | 0.796      | 0.798      | 0.694      | 0.697      | 0.719      | 0.705      |
| 64K   | 0.808      | 0.782      | 0.798      | 0.798      | 0.756      | 0.756      | 0.762      | 0.761      |
| 128K  | 1.563      | 1.566      | 1.549      | 1.548      | 1.455      | 1.454      | 1.481      | 1.485      |
| 256K  | 2.864      | 2.897      | 2.911      | 2.887      | 2.748      | 2.770      | 2.760      | 2.742      |
| 512K  | 4.944      | 4.941      | 5.189      | 5.141      | 4.866      | 4.983      | 4.625      | 4.741      |
| 1M    | 8.366      | 8.015      | 8.536      | 8.055      | 8.299      | 7.955      | 6.913      | 6.298      |
| 2M    | 12.454     | 10.043     | 12.630     | 8.244      | 12.356     | 12.198     | 8.690      | 8.098      |
| 4M    | 16.596     | 10.295     | 16.508     | 9.239      | 16.298     | 16.329     | 9.507      | 8.926      |
| 8M    | 19.664     | 10.461     | 19.701     | 9.334      | 19.598     | 19.568     | 10.236     | 9.177      |
| 16M   | 21.697     | 10.499     | 21.827     | 9.351      | 21.770     | 21.703     | 10.471     | 9.404      |
| 32M   | 23.031     | 10.644     | 23.059     | 9.441      | 23.069     | 22.980     | 10.652     | 9.318      |
| 64M   | 23.767     | 10.628     | 23.723     | 9.306      | 23.734     | 23.645     | 10.660     | 9.238      |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
````

stderr

````text
[W1213 15:45:15.813212660 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:45:15.840870050 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:45:15.841825460 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:45:15.926397660 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:45:15.931908250 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:45:15.947877920 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:45:15.965746490 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:45:15.968403830 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.150 · bounded-branch-standalone-cross · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://192.168.41.150:45260 --nic tcp://192.168.41.150:45262 --result /mf-test/artifacts/bounded-branch-standalone-cross/result.json 
````

environment

````text
2026-12-13T15:48:52Z
mode=standalone topology=cross ip=192.168.41.150 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:50:25Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://192.168.41.150:45260
  Local NIC: tcp://192.168.41.150:45262
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================

+-------+------------+------------+
| Block | D2rH(GB/s) | rH2D(GB/s) |
+-------+------------+------------+
| 256B  | 0.311      | 0.279      |
| 512B  | 0.437      | 0.382      |
| 1K    | 0.548      | 0.464      |
| 2K    | 0.614      | 0.486      |
| 4K    | 0.667      | 0.530      |
| 8K    | 0.678      | 0.549      |
| 16K   | 0.706      | 0.541      |
| 32K   | 0.716      | 0.560      |
| 64K   | 0.733      | 0.635      |
| 128K  | 1.415      | 1.236      |
| 256K  | 2.630      | 2.360      |
| 512K  | 4.752      | 4.257      |
| 1M    | 7.791      | 7.259      |
| 2M    | 11.242     | 11.061     |
| 4M    | 14.090     | 14.701     |
| 8M    | 16.212     | 17.719     |
| 16M   | 17.130     | 19.733     |
| 32M   | 17.798     | 21.010     |
| 64M   | 18.154     | 21.667     |
+-------+------------+------------+
````

stderr

````text
[W1213 15:49:24.451080150 socket.cpp:207] [c10d] The hostname of the client socket cannot be retrieved. err=-3
[W1213 15:49:26.628611960 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:49:27.624846240 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:49:27.661778960 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:49:27.663315170 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:49:27.673390560 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:49:27.674783850 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:49:27.689319530 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:49:27.719501720 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.150 · bounded-branch-standalone-local · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://127.0.0.1:45220 --nic tcp://127.0.0.1:45222 --result /mf-test/artifacts/bounded-branch-standalone-local/result.json 
````

environment

````text
2026-12-13T15:43:30Z
mode=standalone topology=local ip=192.168.41.150 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:44:45Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://127.0.0.1:45220
  Local NIC: tcp://127.0.0.1:45222
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================

+-------+------------+------------+
| Block | D2rH(GB/s) | rH2D(GB/s) |
+-------+------------+------------+
| 256B  | 0.327      | 0.330      |
| 512B  | 0.467      | 0.474      |
| 1K    | 0.599      | 0.593      |
| 2K    | 0.685      | 0.672      |
| 4K    | 0.751      | 0.734      |
| 8K    | 0.798      | 0.774      |
| 16K   | 0.820      | 0.801      |
| 32K   | 0.832      | 0.809      |
| 64K   | 0.841      | 0.836      |
| 128K  | 1.639      | 1.611      |
| 256K  | 3.065      | 2.995      |
| 512K  | 5.470      | 5.229      |
| 1M    | 8.982      | 8.710      |
| 2M    | 12.798     | 12.791     |
| 4M    | 16.228     | 16.508     |
| 8M    | 19.045     | 19.567     |
| 16M   | 20.594     | 21.348     |
| 32M   | 21.527     | 22.439     |
| 64M   | 22.099     | 22.979     |
+-------+------------+------------+
````

stderr

````text
[W1213 15:43:48.738495760 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:49.783081460 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:49.785076610 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:49.793815810 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:49.794798430 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:49.835764950 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:49.844571330 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:49.942238320 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.150 · bounded-master-in_process-cross · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://192.168.41.150:45250 --nic tcp://192.168.41.150:45252 --result /mf-test/artifacts/bounded-master-in_process-cross/result.json 
````

environment

````text
2026-12-13T15:47:37Z
mode=in_process topology=cross ip=192.168.41.150 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:48:38Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rD, D2rH, H2rD, H2rH
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://192.168.41.150:45250
  Local NIC: tcp://192.168.41.150:45252
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:48:37 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 13
2026-12-13 15:48:37 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 8
2026-12-13 15:48:37 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 7
2026-12-13 15:48:37 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 4

+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| Block | D2rD(GB/s) | D2rH(GB/s) | H2rD(GB/s) | H2rH(GB/s) | rD2D(GB/s) | rH2D(GB/s) | rD2H(GB/s) | rH2H(GB/s) |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| 256B  | 0.321      | 0.317      | 0.326      | 0.319      | 0.054      | 0.052      | 0.230      | 0.229      |
| 512B  | 0.451      | 0.445      | 0.437      | 0.446      | 0.096      | 0.107      | 0.303      | 0.321      |
| 1K    | 0.567      | 0.551      | 0.555      | 0.556      | 0.166      | 0.188      | 0.377      | 0.409      |
| 2K    | 0.582      | 0.632      | 0.624      | 0.632      | 0.258      | 0.267      | 0.447      | 0.485      |
| 4K    | 0.670      | 0.677      | 0.670      | 0.673      | 0.367      | 0.348      | 0.491      | 0.537      |
| 8K    | 0.702      | 0.708      | 0.706      | 0.712      | 0.430      | 0.416      | 0.522      | 0.575      |
| 16K   | 0.718      | 0.721      | 0.719      | 0.717      | 0.453      | 0.441      | 0.538      | 0.582      |
| 32K   | 0.728      | 0.730      | 0.729      | 0.731      | 0.589      | 0.586      | 0.589      | 0.594      |
| 64K   | 0.733      | 0.729      | 0.739      | 0.748      | 0.646      | 0.634      | 0.671      | 0.679      |
| 128K  | 1.421      | 1.416      | 1.431      | 1.432      | 1.271      | 1.257      | 1.301      | 1.293      |
| 256K  | 2.698      | 2.677      | 2.706      | 2.690      | 2.445      | 2.446      | 2.488      | 2.415      |
| 512K  | 4.852      | 4.859      | 4.786      | 4.736      | 4.376      | 4.404      | 4.391      | 4.265      |
| 1M    | 8.051      | 7.965      | 7.629      | 7.594      | 7.580      | 7.285      | 7.468      | 7.254      |
| 2M    | 12.246     | 11.320     | 11.369     | 10.757     | 11.425     | 10.768     | 11.054     | 10.555     |
| 4M    | 16.210     | 14.464     | 14.331     | 13.626     | 15.568     | 13.489     | 14.239     | 13.016     |
| 8M    | 19.571     | 16.787     | 16.185     | 15.291     | 19.063     | 15.454     | 16.516     | 14.975     |
| 16M   | 21.731     | 18.482     | 16.660     | 16.279     | 21.445     | 16.555     | 17.964     | 15.915     |
| 32M   | 23.001     | 19.268     | 17.521     | 16.908     | 22.857     | 17.128     | 18.911     | 16.490     |
| 64M   | 23.674     | 19.683     | 17.600     | 17.063     | 23.643     | 17.430     | 19.324     | 16.751     |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
````

stderr

````text
[W1213 15:48:12.601717200 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:48:12.611018390 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:48:13.644655720 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:48:13.800176320 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:48:13.801277040 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:48:13.805349450 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:48:13.809256550 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:48:13.484166490 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.150 · bounded-master-in_process-local · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://127.0.0.1:45210 --nic tcp://127.0.0.1:45212 --result /mf-test/artifacts/bounded-master-in_process-local/result.json 
````

environment

````text
2026-12-13T15:42:38Z
mode=in_process topology=local ip=192.168.41.150 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:43:20Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rD, D2rH, H2rD, H2rH, rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://127.0.0.1:45210
  Local NIC: tcp://127.0.0.1:45212
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:43:18 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 7
2026-12-13 15:43:18 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 4
2026-12-13 15:43:18 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 2
2026-12-13 15:43:18 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 1
2026-12-13 15:43:18 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 5
2026-12-13 15:43:18 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 5
2026-12-13 15:43:18 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 2

+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| Block | D2rD(GB/s) | D2rH(GB/s) | H2rD(GB/s) | H2rH(GB/s) | rD2D(GB/s) | rH2D(GB/s) | rD2H(GB/s) | rH2H(GB/s) |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| 256B  | 0.327      | 0.332      | 0.339      | 0.332      | 0.056      | 0.060      | 0.218      | 0.219      |
| 512B  | 0.481      | 0.477      | 0.482      | 0.474      | 0.111      | 0.109      | 0.325      | 0.326      |
| 1K    | 0.607      | 0.581      | 0.600      | 0.604      | 0.188      | 0.181      | 0.429      | 0.433      |
| 2K    | 0.692      | 0.693      | 0.686      | 0.690      | 0.282      | 0.278      | 0.523      | 0.519      |
| 4K    | 0.742      | 0.726      | 0.734      | 0.742      | 0.378      | 0.376      | 0.597      | 0.600      |
| 8K    | 0.782      | 0.786      | 0.727      | 0.768      | 0.450      | 0.463      | 0.640      | 0.639      |
| 16K   | 0.793      | 0.802      | 0.785      | 0.790      | 0.504      | 0.516      | 0.664      | 0.656      |
| 32K   | 0.802      | 0.810      | 0.801      | 0.800      | 0.708      | 0.709      | 0.738      | 0.722      |
| 64K   | 0.802      | 0.816      | 0.805      | 0.804      | 0.758      | 0.769      | 0.746      | 0.751      |
| 128K  | 1.515      | 1.584      | 1.552      | 1.568      | 1.483      | 1.483      | 1.524      | 1.494      |
| 256K  | 2.945      | 2.983      | 2.862      | 2.851      | 2.782      | 2.797      | 2.849      | 2.759      |
| 512K  | 5.247      | 5.249      | 4.916      | 4.872      | 4.998      | 4.873      | 4.957      | 4.857      |
| 1M    | 8.639      | 8.299      | 7.669      | 7.466      | 8.275      | 7.495      | 7.839      | 6.718      |
| 2M    | 12.788     | 11.219     | 10.318     | 9.442      | 12.285     | 10.830     | 10.458     | 9.128      |
| 4M    | 16.642     | 12.932     | 12.400     | 10.219     | 16.421     | 12.576     | 12.590     | 10.413     |
| 8M    | 19.819     | 14.105     | 14.220     | 10.783     | 19.645     | 14.018     | 14.197     | 10.673     |
| 16M   | 21.909     | 14.927     | 14.864     | 10.876     | 21.797     | 14.823     | 14.953     | 10.835     |
| 32M   | 23.133     | 15.411     | 15.463     | 10.914     | 22.973     | 15.359     | 15.457     | 10.863     |
| 64M   | 23.780     | 15.626     | 15.684     | 10.929     | 23.748     | 15.614     | 15.682     | 10.880     |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
````

stderr

````text
[W1213 15:42:59.673846770 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:00.730903680 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:00.734997790 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:00.736449740 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:00.747749410 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:00.748265460 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:00.755513570 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:43:00.761271890 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.150 · bounded-master-standalone-cross · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://192.168.41.150:45240 --nic tcp://192.168.41.150:45242 --result /mf-test/artifacts/bounded-master-standalone-cross/result.json 
````

environment

````text
2026-12-13T15:45:40Z
mode=standalone topology=cross ip=192.168.41.150 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:47:31Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://192.168.41.150:45240
  Local NIC: tcp://192.168.41.150:45242
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================

+-------+------------+------------+
| Block | D2rH(GB/s) | rH2D(GB/s) |
+-------+------------+------------+
| 256B  | 0.313      | 0.060      |
| 512B  | 0.437      | 0.114      |
| 1K    | 0.547      | 0.178      |
| 2K    | 0.616      | 0.267      |
| 4K    | 0.663      | 0.351      |
| 8K    | 0.695      | 0.418      |
| 16K   | 0.699      | 0.451      |
| 32K   | 0.703      | 0.571      |
| 64K   | 0.716      | 0.636      |
| 128K  | 1.404      | 1.261      |
| 256K  | 2.651      | 2.376      |
| 512K  | 4.691      | 4.329      |
| 1M    | 7.729      | 7.282      |
| 2M    | 11.228     | 11.067     |
| 4M    | 14.293     | 14.663     |
| 8M    | 16.105     | 17.863     |
| 16M   | 17.193     | 19.824     |
| 32M   | 17.835     | 20.991     |
| 64M   | 18.020     | 21.557     |
+-------+------------+------------+
````

stderr

````text
[W1213 15:46:27.313823720 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:46:28.363147880 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:46:28.376296960 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:46:28.392597340 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:46:28.402681860 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:46:28.404324720 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:46:28.424903450 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:46:28.493273750 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.150 · bounded-master-standalone-local · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://127.0.0.1:45200 --nic tcp://127.0.0.1:45202 --result /mf-test/artifacts/bounded-master-standalone-local/result.json 
````

environment

````text
2026-12-13T15:41:15Z
mode=standalone topology=local ip=192.168.41.150 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:42:33Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://127.0.0.1:45200
  Local NIC: tcp://127.0.0.1:45202
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================

+-------+------------+------------+
| Block | D2rH(GB/s) | rH2D(GB/s) |
+-------+------------+------------+
| 256B  | 0.318      | 0.052      |
| 512B  | 0.447      | 0.098      |
| 1K    | 0.580      | 0.172      |
| 2K    | 0.672      | 0.264      |
| 4K    | 0.731      | 0.374      |
| 8K    | 0.766      | 0.461      |
| 16K   | 0.735      | 0.511      |
| 32K   | 0.804      | 0.766      |
| 64K   | 0.810      | 0.811      |
| 128K  | 1.578      | 1.571      |
| 256K  | 2.997      | 2.943      |
| 512K  | 5.325      | 5.091      |
| 1M    | 8.723      | 8.501      |
| 2M    | 12.607     | 12.239     |
| 4M    | 16.093     | 16.500     |
| 8M    | 18.760     | 19.560     |
| 16M   | 20.217     | 21.310     |
| 32M   | 20.952     | 22.351     |
| 64M   | 21.975     | 22.936     |
+-------+------------+------------+
````

stderr

````text
[W1213 15:41:34.055613300 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:41:34.083298130 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:41:34.095833910 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:41:34.099063380 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:41:34.120764990 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:41:34.124094650 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:41:34.187244010 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:41:34.310248040 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.150 · performance-branch-in_process-cross · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://192.168.41.150:45050 --nic tcp://192.168.41.150:45052 --result /mf-test/artifacts/performance-branch-in_process-cross/result.json 
````

environment

````text
2026-12-13T15:31:16Z
mode=in_process topology=cross ip=192.168.41.150 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:32:27Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rD, D2rH, H2rD, H2rH
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://192.168.41.150:45050
  Local NIC: tcp://192.168.41.150:45052
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 9 lAddr: 0x12c041f32700 rAddr: 0x100000240932700 size: 256 write: 1
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 9 lAddr: 0x12c041f32700 rAddr: 0x100000240932700 size: 256
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 37671, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 1 remoteRankId: 9 batchSize: 524288
2026-12-13 15:32:25 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 1 destRank: 9
2026-12-13 15:32:25 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 8 lAddr: 0x12c042028a00 rAddr: 0x100000200a28a00 size: 256 write: 1
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 8 lAddr: 0x12c042028a00 rAddr: 0x100000200a28a00 size: 256
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 41610, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 0 remoteRankId: 8 batchSize: 524288
2026-12-13 15:32:25 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 0 destRank: 8
2026-12-13 15:32:25 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 12 lAddr: 0x12c041ee4a00 rAddr: 0x1000003008e4a00 size: 256 write: 1
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 12 lAddr: 0x12c041ee4a00 rAddr: 0x1000003008e4a00 size: 256
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 36426, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 4 remoteRankId: 12 batchSize: 524288
2026-12-13 15:32:25 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 4 destRank: 12
2026-12-13 15:32:25 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 11 lAddr: 0x12c0420f4600 rAddr: 0x1000002c0af4600 size: 256 write: 1
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 11 lAddr: 0x12c0420f4600 rAddr: 0x1000002c0af4600 size: 256
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 44870, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 3 remoteRankId: 11 batchSize: 524288
2026-12-13 15:32:25 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 3 destRank: 11
2026-12-13 15:32:25 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 10 lAddr: 0x12c042002500 rAddr: 0x100000280a02500 size: 256 write: 1
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 10 lAddr: 0x12c042002500 rAddr: 0x100000280a02500 size: 256
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 40997, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 2 remoteRankId: 10 batchSize: 524288
2026-12-13 15:32:25 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 2 destRank: 10
2026-12-13 15:32:25 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 15 lAddr: 0x12c042031900 rAddr: 0x1000003c0a31900 size: 256 write: 1
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 15 lAddr: 0x12c042031900 rAddr: 0x1000003c0a31900 size: 256
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 41753, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 7 remoteRankId: 15 batchSize: 524288
2026-12-13 15:32:25 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 7 destRank: 15
2026-12-13 15:32:25 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 14 lAddr: 0x12c04212a300 rAddr: 0x100000380b2a300 size: 256 write: 1
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 14 lAddr: 0x12c04212a300 rAddr: 0x100000380b2a300 size: 256
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 45731, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 6 remoteRankId: 14 batchSize: 524288
2026-12-13 15:32:25 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 6 destRank: 14
2026-12-13 15:32:25 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 13 lAddr: 0x12c042164400 rAddr: 0x100000340b64400 size: 256 write: 1
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 13 lAddr: 0x12c042164400 rAddr: 0x100000340b64400 size: 256
2026-12-13 15:32:25 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 46660, ret: 328100
2026-12-13 15:32:25 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 5 remoteRankId: 13 batchSize: 524288
2026-12-13 15:32:25 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 5 destRank: 13
2026-12-13 15:32:25 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:32:25 ERROR [AccLink acc_tcp_link_default.h:433 SendPostProcess] Failed to send msg to peer in link 6, reset by peer
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1213 15:32:14.009967350 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:14.064775790 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:14.159607590 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:14.164427360 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:14.169165990 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:15.084682550 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:15.086883750 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:15.092779270 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-13 15:32:25,404 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=1 error=direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:32:25,418 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=0 error=direction=D2rD block_size=256 peer=8: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:32:25,422 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=3 error=direction=D2rD block_size=256 peer=11: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:32:25,425 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=2 error=direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:32:25,428 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=4 error=direction=D2rD block_size=256 peer=12: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:32:25,429 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=7 error=direction=D2rD block_size=256 peer=15: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:32:25,437 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=5 error=direction=D2rD block_size=256 peer=13: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:32:25,444 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=6 error=direction=D2rD block_size=256 peer=14: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=direction=D2rD block_size=256 peer=8: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rD block_size=256 peer=11: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=direction=D2rD block_size=256 peer=12: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=direction=D2rD block_size=256 peer=13: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=direction=D2rD block_size=256 peer=14: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=direction=D2rD block_size=256 peer=15: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:32:26+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
````

</details>

<details><summary>.150 · performance-branch-in_process-local · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://127.0.0.1:45010 --nic tcp://127.0.0.1:45012 --result /mf-test/artifacts/performance-branch-in_process-local/result.json 
````

environment

````text
2026-12-13T15:26:48Z
mode=in_process topology=local ip=192.168.41.150 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:27:17Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rD, D2rH, H2rD, H2rH, rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://127.0.0.1:45010
  Local NIC: tcp://127.0.0.1:45012
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 4 lAddr: 0x12c041fbd400 rAddr: 0x1000001009bd400 size: 256 write: 1
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 4 lAddr: 0x12c041fbd400 rAddr: 0x1000001009bd400 size: 256
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 39892, ret: 328100
2026-12-13 15:27:15 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 0 remoteRankId: 4 batchSize: 524288
2026-12-13 15:27:15 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 0 destRank: 4
2026-12-13 15:27:15 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 6 lAddr: 0x12c0420a5200 rAddr: 0x100000180aa5200 size: 256 write: 1
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 6 lAddr: 0x12c0420a5200 rAddr: 0x100000180aa5200 size: 256
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 43602, ret: 328100
2026-12-13 15:27:15 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 2 remoteRankId: 6 batchSize: 524288
2026-12-13 15:27:15 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 2 destRank: 6
2026-12-13 15:27:15 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 7 lAddr: 0x12c042127100 rAddr: 0x1000001c0b27100 size: 256 write: 1
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 7 lAddr: 0x12c042127100 rAddr: 0x1000001c0b27100 size: 256
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 45681, ret: 328100
2026-12-13 15:27:15 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 3 remoteRankId: 7 batchSize: 524288
2026-12-13 15:27:15 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 3 destRank: 7
2026-12-13 15:27:15 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 5 lAddr: 0x12c042166200 rAddr: 0x100000140b66200 size: 256 write: 1
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 5 lAddr: 0x12c042166200 rAddr: 0x100000140b66200 size: 256
2026-12-13 15:27:15 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 46690, ret: 328100
2026-12-13 15:27:15 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 1 remoteRankId: 5 batchSize: 524288
2026-12-13 15:27:15 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 1 destRank: 5
2026-12-13 15:27:15 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:27:15 ERROR [AccLink acc_tcp_link_default.h:433 SendPostProcess] Failed to send msg to peer in link 8, reset by peer
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1213 15:27:09.347511220 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:27:09.491383150 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:27:09.495181240 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:27:09.506522720 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:27:09.515536900 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:27:09.526941320 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:27:10.325904240 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:27:10.337314150 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-13 15:27:15,701 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=0 error=direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:27:15,703 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=5 error=peer failed: rank=0: direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:27:15,703 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=6 error=peer failed: rank=0: direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:27:15,703 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=7 error=peer failed: rank=0: direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:27:15,703 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=4 error=peer failed: rank=0: direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:27:15,714 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=2 error=direction=D2rD block_size=256 peer=6: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:27:15,735 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=3 error=direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:27:15,750 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=1 error=direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rD block_size=256 peer=6: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=peer failed: rank=0: direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=peer failed: rank=0: direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=peer failed: rank=0: direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=peer failed: rank=0: direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:27:16+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
````

</details>

<details><summary>.150 · performance-branch-standalone-cross · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://192.168.41.150:45040 --nic tcp://192.168.41.150:45042 --result /mf-test/artifacts/performance-branch-standalone-cross/result.json 
````

environment

````text
2026-12-13T15:29:47Z
mode=standalone topology=cross ip=192.168.41.150 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:31:04Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://192.168.41.150:45040
  Local NIC: tcp://192.168.41.150:45042
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:31:01 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=6 write=1 ret=328100
2026-12-13 15:31:01 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=41475
2026-12-13 15:31:01 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=1 write=1 ret=328100
2026-12-13 15:31:01 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=43877
2026-12-13 15:31:01 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=3 write=1 ret=328100
2026-12-13 15:31:01 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=41068
2026-12-13 15:31:01 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=4 write=1 ret=328100
2026-12-13 15:31:01 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=41950
2026-12-13 15:31:01 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=2 write=1 ret=328100
2026-12-13 15:31:01 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=42639
2026-12-13 15:31:01 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 7 remoteRankId: 9 batchSize: 524288
2026-12-13 15:31:01 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 7 destRank: 9
2026-12-13 15:31:01 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:31:01 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=5 write=1 ret=328100
2026-12-13 15:31:01 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=41821
2026-12-13 15:31:01 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=7 write=1 ret=328100
2026-12-13 15:31:01 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=48203
2026-12-13 15:31:01 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 4 remoteRankId: 9 batchSize: 524288
2026-12-13 15:31:01 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 4 destRank: 9
2026-12-13 15:31:01 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:31:01 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 6 remoteRankId: 9 batchSize: 524288
2026-12-13 15:31:01 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 6 destRank: 9
2026-12-13 15:31:01 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:31:01 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 3 remoteRankId: 9 batchSize: 524288
2026-12-13 15:31:01 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 3 destRank: 9
2026-12-13 15:31:01 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:31:01 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=0 write=1 ret=328100
2026-12-13 15:31:01 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=52406
2026-12-13 15:31:01 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 5 remoteRankId: 9 batchSize: 524288
2026-12-13 15:31:01 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 5 destRank: 9
2026-12-13 15:31:01 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:31:01 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 2 remoteRankId: 9 batchSize: 524288
2026-12-13 15:31:01 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 2 destRank: 9
2026-12-13 15:31:01 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:31:01 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 1 remoteRankId: 9 batchSize: 524288
2026-12-13 15:31:01 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 1 destRank: 9
2026-12-13 15:31:01 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:31:01 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 8 remoteRankId: 9 batchSize: 524288
2026-12-13 15:31:01 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 8 destRank: 9
2026-12-13 15:31:01 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1213 15:30:33.476752600 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:30:34.480524200 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:30:34.493093400 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:30:34.513947730 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:30:34.520415330 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:30:34.520500380 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:30:34.530447780 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:30:34.544216090 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-13 15:31:01,527 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=6 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:31:01,530 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=Provider error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:31:01,538 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=3 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:31:01,540 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=5 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:31:01,545 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=2 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:31:01,547 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=4 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:31:01,549 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=1 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:31:01,578 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=0 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:31:01,587 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=8 device=7 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:31:03+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=process exited with code 1
````

</details>

<details><summary>.150 · performance-branch-standalone-local · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://127.0.0.1:45000 --nic tcp://127.0.0.1:45002 --result /mf-test/artifacts/performance-branch-standalone-local/result.json 
````

environment

````text
2026-12-13T15:25:57Z
mode=standalone topology=local ip=192.168.41.150 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:26:41Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://127.0.0.1:45000
  Local NIC: tcp://127.0.0.1:45002
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:26:39 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=0 write=1 ret=328100
2026-12-13 15:26:39 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=41486
2026-12-13 15:26:39 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=6 write=1 ret=328100
2026-12-13 15:26:39 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=42686
2026-12-13 15:26:39 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=4 write=1 ret=328100
2026-12-13 15:26:39 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=40861
2026-12-13 15:26:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 1 remoteRankId: 0 batchSize: 524288
2026-12-13 15:26:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 1 destRank: 0
2026-12-13 15:26:39 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:26:39 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=1 write=1 ret=328100
2026-12-13 15:26:39 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=43238
2026-12-13 15:26:39 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=7 write=1 ret=328100
2026-12-13 15:26:39 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=45022
2026-12-13 15:26:39 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=5 write=1 ret=328100
2026-12-13 15:26:39 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=45102
2026-12-13 15:26:39 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=3 write=1 ret=328100
2026-12-13 15:26:39 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=46503
2026-12-13 15:26:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 5 remoteRankId: 0 batchSize: 524288
2026-12-13 15:26:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 5 destRank: 0
2026-12-13 15:26:39 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:26:39 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=2 write=1 ret=328100
2026-12-13 15:26:39 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=48949
2026-12-13 15:26:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 8 remoteRankId: 0 batchSize: 524288
2026-12-13 15:26:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 8 destRank: 0
2026-12-13 15:26:39 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:26:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 7 remoteRankId: 0 batchSize: 524288
2026-12-13 15:26:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 7 destRank: 0
2026-12-13 15:26:39 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:26:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 2 remoteRankId: 0 batchSize: 524288
2026-12-13 15:26:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 2 destRank: 0
2026-12-13 15:26:39 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:26:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 6 remoteRankId: 0 batchSize: 524288
2026-12-13 15:26:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 6 destRank: 0
2026-12-13 15:26:39 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:26:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 4 remoteRankId: 0 batchSize: 524288
2026-12-13 15:26:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 4 destRank: 0
2026-12-13 15:26:39 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:26:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 3 remoteRankId: 0 batchSize: 524288
2026-12-13 15:26:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 3 destRank: 0
2026-12-13 15:26:39 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1213 15:26:11.322807020 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:26:12.344118900 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:26:12.357420780 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:26:12.359037960 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:26:12.366546030 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:26:12.404058900 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:26:12.429054510 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:26:12.435137420 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-13 15:26:39,164 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=0 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:26:39,168 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=Provider error=peer failed: rank=1: direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:26:39,187 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=4 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:26:39,193 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=8 device=7 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:26:39,197 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=6 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:26:39,213 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=1 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:26:39,214 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=5 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:26:39,236 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=3 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:26:39,266 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=2 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=peer failed: rank=1: direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:26:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=process exited with code 1
````

</details>

<details><summary>.150 · performance-master-in_process-cross · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://192.168.41.150:45030 --nic tcp://192.168.41.150:45032 --result /mf-test/artifacts/performance-master-in_process-cross/result.json 
````

environment

````text
2026-12-13T15:28:39Z
mode=in_process topology=cross ip=192.168.41.150 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:29:41Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rD, D2rH, H2rD, H2rH
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://192.168.41.150:45030
  Local NIC: tcp://192.168.41.150:45032
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 10 lAddr: 0x12c041f66d00 rAddr: 0x100000280966d00 size: 256 write: 1
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 10 lAddr: 0x12c041f66d00 rAddr: 0x100000280966d00 size: 256
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 38509, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 2 remoteRankId: 10 batchSize: 524288
2026-12-13 15:29:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 2 destRank: 10
2026-12-13 15:29:39 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 12 lAddr: 0x12c042110600 rAddr: 0x100000300b10600 size: 256 write: 1
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 12 lAddr: 0x12c042110600 rAddr: 0x100000300b10600 size: 256
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 45318, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 4 remoteRankId: 12 batchSize: 524288
2026-12-13 15:29:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 4 destRank: 12
2026-12-13 15:29:39 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 15 lAddr: 0x12c041ff1500 rAddr: 0x1000003c09f1500 size: 256 write: 1
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 15 lAddr: 0x12c041ff1500 rAddr: 0x1000003c09f1500 size: 256
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 40725, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 7 remoteRankId: 15 batchSize: 524288
2026-12-13 15:29:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 7 destRank: 15
2026-12-13 15:29:39 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 9 lAddr: 0x12c0420c5700 rAddr: 0x100000240ac5700 size: 256 write: 1
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 9 lAddr: 0x12c0420c5700 rAddr: 0x100000240ac5700 size: 256
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 44119, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 1 remoteRankId: 9 batchSize: 524288
2026-12-13 15:29:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 1 destRank: 9
2026-12-13 15:29:39 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 11 lAddr: 0x12c042063000 rAddr: 0x1000002c0a63000 size: 256 write: 1
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 11 lAddr: 0x12c042063000 rAddr: 0x1000002c0a63000 size: 256
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 42544, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 3 remoteRankId: 11 batchSize: 524288
2026-12-13 15:29:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 3 destRank: 11
2026-12-13 15:29:39 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 13 lAddr: 0x12c042079800 rAddr: 0x100000340a79800 size: 256 write: 1
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 13 lAddr: 0x12c042079800 rAddr: 0x100000340a79800 size: 256
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 42904, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 5 remoteRankId: 13 batchSize: 524288
2026-12-13 15:29:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 5 destRank: 13
2026-12-13 15:29:39 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 14 lAddr: 0x12c042123000 rAddr: 0x100000380b23000 size: 256 write: 1
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 14 lAddr: 0x12c042123000 rAddr: 0x100000380b23000 size: 256
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 45616, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 6 remoteRankId: 14 batchSize: 524288
2026-12-13 15:29:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 6 destRank: 14
2026-12-13 15:29:39 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:802 RemoteIO] no qp to rankId: 8
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: -1 rankId: 8 lAddr: 0x12c04288c100 rAddr: 0x10000020128c100 size: 256
2026-12-13 15:29:39 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 75969, ret: -1
2026-12-13 15:29:39 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 0 remoteRankId: 8 batchSize: 524288
2026-12-13 15:29:39 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 0 destRank: 8
2026-12-13 15:29:39 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: -1
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1213 15:29:29.048403590 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:29:29.101393390 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:29:29.172639410 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:29:29.173697580 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:29:29.179160320 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:29:30.009958440 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:29:30.028697110 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:29:30.028697040 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-13 15:29:39,823 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=2 error=direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:29:39,846 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=4 error=direction=D2rD block_size=256 peer=12: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:29:39,849 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=7 error=direction=D2rD block_size=256 peer=15: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:29:39,850 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=1 error=direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:29:39,858 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=3 error=direction=D2rD block_size=256 peer=11: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:29:39,862 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=5 error=direction=D2rD block_size=256 peer=13: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:29:39,866 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=6 error=direction=D2rD block_size=256 peer=14: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:29:40,023 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=0 error=direction=D2rD block_size=256 peer=8: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=direction=D2rD block_size=256 peer=8: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rD block_size=256 peer=11: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=direction=D2rD block_size=256 peer=12: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=direction=D2rD block_size=256 peer=13: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=direction=D2rD block_size=256 peer=14: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=direction=D2rD block_size=256 peer=15: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:29:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
````

</details>

<details><summary>.150 · performance-master-in_process-local · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://127.0.0.1:44990 --nic tcp://127.0.0.1:44992 --result /mf-test/artifacts/performance-master-in_process-local/result.json 
````

environment

````text
2026-12-13T15:25:13Z
mode=in_process topology=local ip=192.168.41.150 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:25:52Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rD, D2rH, H2rD, H2rH, rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://127.0.0.1:44990
  Local NIC: tcp://127.0.0.1:44992
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 7 lAddr: 0x12c041fce500 rAddr: 0x1000001c09ce500 size: 256 write: 1
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 7 lAddr: 0x12c041fce500 rAddr: 0x1000001c09ce500 size: 256
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 40165, ret: 328100
2026-12-13 15:25:50 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 3 remoteRankId: 7 batchSize: 524288
2026-12-13 15:25:50 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 3 destRank: 7
2026-12-13 15:25:50 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 4 lAddr: 0x12c04204a700 rAddr: 0x100000100a4a700 size: 256 write: 1
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 4 lAddr: 0x12c04204a700 rAddr: 0x100000100a4a700 size: 256
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 42151, ret: 328100
2026-12-13 15:25:50 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 0 remoteRankId: 4 batchSize: 524288
2026-12-13 15:25:50 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 0 destRank: 4
2026-12-13 15:25:50 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 6 lAddr: 0x12c04202c200 rAddr: 0x100000180a2c200 size: 256 write: 1
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 6 lAddr: 0x12c04202c200 rAddr: 0x100000180a2c200 size: 256
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 41666, ret: 328100
2026-12-13 15:25:50 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 2 remoteRankId: 6 batchSize: 524288
2026-12-13 15:25:50 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 2 destRank: 6
2026-12-13 15:25:50 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 5 lAddr: 0x12c04212b400 rAddr: 0x100000140b2b400 size: 256 write: 1
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 5 lAddr: 0x12c04212b400 rAddr: 0x100000140b2b400 size: 256
2026-12-13 15:25:50 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 45748, ret: 328100
2026-12-13 15:25:50 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 1 remoteRankId: 5 batchSize: 524288
2026-12-13 15:25:50 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 1 destRank: 5
2026-12-13 15:25:50 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1213 15:25:44.147475770 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:25:45.172765710 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:25:45.201993090 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:25:45.205483820 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:25:45.206600840 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:25:45.215529460 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:25:45.217576940 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:25:45.329114610 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-13 15:25:50,688 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=3 error=direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:25:50,689 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=6 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:25:50,689 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=7 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:25:50,690 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=5 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:25:50,690 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=4 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:25:50,702 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=0 error=direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:25:50,702 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=1 error=direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13 15:25:50,702 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=2 error=direction=D2rD block_size=256 peer=6: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rD block_size=256 peer=6: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-13T15:25:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
````

</details>

<details><summary>.150 · performance-master-standalone-cross · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://192.168.41.150:45020 --nic tcp://192.168.41.150:45022 --result /mf-test/artifacts/performance-master-standalone-cross/result.json 
````

environment

````text
2026-12-13T15:27:33Z
mode=standalone topology=cross ip=192.168.41.150 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:28:33Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://192.168.41.150:45020
  Local NIC: tcp://192.168.41.150:45022
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:28:30 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=3 write=1 ret=328100
2026-12-13 15:28:30 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=42476
2026-12-13 15:28:30 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=4 write=1 ret=328100
2026-12-13 15:28:30 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=44399
2026-12-13 15:28:30 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=7 write=1 ret=328100
2026-12-13 15:28:30 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=43773
2026-12-13 15:28:30 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=1 write=1 ret=328100
2026-12-13 15:28:30 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=47642
2026-12-13 15:28:30 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=5 write=1 ret=328100
2026-12-13 15:28:30 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=46683
2026-12-13 15:28:30 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=0 write=1 ret=328100
2026-12-13 15:28:30 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=51058
2026-12-13 15:28:30 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=6 write=1 ret=328100
2026-12-13 15:28:30 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=43691
2026-12-13 15:28:30 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 4 remoteRankId: 9 batchSize: 524288
2026-12-13 15:28:30 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 4 destRank: 9
2026-12-13 15:28:30 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:28:30 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 5 remoteRankId: 9 batchSize: 524288
2026-12-13 15:28:30 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 5 destRank: 9
2026-12-13 15:28:30 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:28:30 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 8 remoteRankId: 9 batchSize: 524288
2026-12-13 15:28:30 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 8 destRank: 9
2026-12-13 15:28:30 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:28:30 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 7 remoteRankId: 9 batchSize: 524288
2026-12-13 15:28:30 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 7 destRank: 9
2026-12-13 15:28:30 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:28:30 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=2 write=1 ret=328100
2026-12-13 15:28:30 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=9 index=54637
2026-12-13 15:28:30 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 6 remoteRankId: 9 batchSize: 524288
2026-12-13 15:28:30 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 6 destRank: 9
2026-12-13 15:28:30 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:28:30 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 1 remoteRankId: 9 batchSize: 524288
2026-12-13 15:28:30 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 1 destRank: 9
2026-12-13 15:28:30 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:28:30 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 2 remoteRankId: 9 batchSize: 524288
2026-12-13 15:28:30 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 2 destRank: 9
2026-12-13 15:28:30 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:28:30 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 3 remoteRankId: 9 batchSize: 524288
2026-12-13 15:28:30 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 3 destRank: 9
2026-12-13 15:28:30 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1213 15:28:04.287055230 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:28:05.257360050 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:28:05.293653620 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:28:05.298425650 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:28:05.303333100 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:28:05.329819560 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:28:05.343464530 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:28:05.370753770 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-13 15:28:30,874 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=3 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:28:30,877 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=Provider error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:28:30,904 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=6 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:28:30,902 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=4 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:28:30,904 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=8 device=7 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:28:30,916 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=5 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:28:30,917 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=0 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:28:30,923 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=1 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:28:30,954 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=2 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:28:32+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=process exited with code 1
````

</details>

<details><summary>.150 · performance-master-standalone-local · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://127.0.0.1:44980 --nic tcp://127.0.0.1:44982 --result /mf-test/artifacts/performance-master-standalone-local/result.json 
````

environment

````text
2026-12-13T15:24:21Z
mode=standalone topology=local ip=192.168.41.150 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:25:07Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://127.0.0.1:44980
  Local NIC: tcp://127.0.0.1:44982
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-13 15:25:04 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=0 write=1 ret=328100
2026-12-13 15:25:04 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=39543
2026-12-13 15:25:04 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=5 write=1 ret=328100
2026-12-13 15:25:04 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=41852
2026-12-13 15:25:04 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=7 write=1 ret=328100
2026-12-13 15:25:04 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=42580
2026-12-13 15:25:04 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=1 write=1 ret=328100
2026-12-13 15:25:04 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=40116
2026-12-13 15:25:04 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=6 write=1 ret=328100
2026-12-13 15:25:04 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=44381
2026-12-13 15:25:04 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 1 remoteRankId: 0 batchSize: 524288
2026-12-13 15:25:04 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 1 destRank: 0
2026-12-13 15:25:04 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:25:04 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=2 write=1 ret=328100
2026-12-13 15:25:04 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=46360
2026-12-13 15:25:04 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=4 write=1 ret=328100
2026-12-13 15:25:04 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=44859
2026-12-13 15:25:04 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 2 remoteRankId: 0 batchSize: 524288
2026-12-13 15:25:04 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 2 destRank: 0
2026-12-13 15:25:04 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:25:04 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 6 remoteRankId: 0 batchSize: 524288
2026-12-13 15:25:04 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 6 destRank: 0
2026-12-13 15:25:04 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:25:04 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 8 remoteRankId: 0 batchSize: 524288
2026-12-13 15:25:04 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 8 destRank: 0
2026-12-13 15:25:04 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:25:04 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 3 remoteRankId: 0 batchSize: 524288
2026-12-13 15:25:04 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 3 destRank: 0
2026-12-13 15:25:04 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:25:04 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 7 remoteRankId: 0 batchSize: 524288
2026-12-13 15:25:04 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 7 destRank: 0
2026-12-13 15:25:04 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:25:04 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=3 write=1 ret=328100
2026-12-13 15:25:04 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=53736
2026-12-13 15:25:04 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 5 remoteRankId: 0 batchSize: 524288
2026-12-13 15:25:04 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 5 destRank: 0
2026-12-13 15:25:04 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-13 15:25:04 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 4 remoteRankId: 0 batchSize: 524288
2026-12-13 15:25:04 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 4 destRank: 0
2026-12-13 15:25:04 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1213 15:24:38.590149340 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:24:40.617513500 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:24:40.637738530 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:24:40.676224880 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:24:40.679631720 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:24:40.682435390 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:24:40.752062090 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:24:40.825373980 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-13 15:25:04,909 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=0 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:25:04,912 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=Provider error=peer failed: rank=1: direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:25:04,917 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=1 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:25:04,934 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=5 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:25:04,936 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=8 device=7 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:25:04,939 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=2 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:25:04,943 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=6 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:25:04,957 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=4 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13 15:25:05,012 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=3 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=peer failed: rank=1: direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-13T15:25:06+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=process exited with code 1
````

</details>

<details><summary>.150 · retry-master-standalone-local · exit 143</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://127.0.0.1:45100 --nic tcp://127.0.0.1:45102 --result /mf-test/artifacts/retry-master-standalone-local/result.json 
````

environment

````text
2026-12-13T15:32:36Z
mode=standalone topology=local ip=192.168.41.150 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-13T15:40:55Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://127.0.0.1:45100
  Local NIC: tcp://127.0.0.1:45102
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
````

stderr

````text
[W1213 15:32:55.137703070 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:56.177335160 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:56.211707400 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:56.214931990 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:56.247898880 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:56.248806890 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:56.249221140 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1213 15:32:56.263663260 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
/usr/local/python3.12.16/lib/python3.12/multiprocessing/resource_tracker.py:279: UserWarning: resource_tracker: There appear to be 8 leaked semaphore objects to clean up at shutdown
  warnings.warn('resource_tracker: There appear to be %d '
````

</details>

<details><summary>.143 · bounded-branch-in_process-cross · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://192.168.41.150:45270 --nic tcp://192.168.41.143:45272 --result /mf-test/artifacts/bounded-branch-in_process-cross/result.json 
````

environment

````text
2026-12-14T15:52:45Z
mode=in_process topology=cross ip=192.168.41.143 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:53:54Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://192.168.41.150:45270
  Local NIC: tcp://192.168.41.143:45272
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
[benchmark] Waiting for 192.168.41.150. If you have not started it yet, run the same command on 192.168.41.150.

+-------+------------+------------+------------+------------+
| Block | rD2D(GB/s) | rH2D(GB/s) | rD2H(GB/s) | rH2H(GB/s) |
+-------+------------+------------+------------+------------+
| 256B  | 0.291      | 0.292      | 0.292      | 0.291      |
| 512B  | 0.402      | 0.402      | 0.402      | 0.387      |
| 1K    | 0.488      | 0.487      | 0.487      | 0.473      |
| 2K    | 0.532      | 0.532      | 0.524      | 0.523      |
| 4K    | 0.559      | 0.564      | 0.565      | 0.553      |
| 8K    | 0.579      | 0.579      | 0.585      | 0.565      |
| 16K   | 0.589      | 0.584      | 0.597      | 0.583      |
| 32K   | 0.595      | 0.585      | 0.599      | 0.587      |
| 64K   | 0.662      | 0.684      | 0.670      | 0.663      |
| 128K  | 1.297      | 1.302      | 1.315      | 1.261      |
| 256K  | 2.468      | 2.462      | 2.396      | 2.436      |
| 512K  | 4.526      | 4.473      | 4.411      | 4.311      |
| 1M    | 7.554      | 7.434      | 7.460      | 7.177      |
| 2M    | 11.601     | 10.774     | 10.700     | 10.001     |
| 4M    | 15.696     | 14.019     | 13.523     | 12.647     |
| 8M    | 19.041     | 16.244     | 15.414     | 14.058     |
| 16M   | 21.472     | 17.614     | 16.819     | 15.017     |
| 32M   | 22.902     | 18.404     | 17.616     | 15.554     |
| 64M   | 23.627     | 18.843     | 17.931     | 15.871     |
+-------+------------+------------+------------+------------+
````

stderr

````text
[W1214 15:53:28.037744110 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:53:28.051621370 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:53:28.054513180 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:53:28.056449160 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:53:28.062090420 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:53:28.069558330 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:53:28.076225620 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:53:28.124429510 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.143 · bounded-branch-in_process-local · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://127.0.0.1:45230 --nic tcp://127.0.0.1:45232 --result /mf-test/artifacts/bounded-branch-in_process-local/result.json 
````

environment

````text
2026-12-14T15:46:59Z
mode=in_process topology=local ip=192.168.41.143 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:47:42Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rD, D2rH, H2rD, H2rH, rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://127.0.0.1:45230
  Local NIC: tcp://127.0.0.1:45232
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================

+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| Block | D2rD(GB/s) | D2rH(GB/s) | H2rD(GB/s) | H2rH(GB/s) | rD2D(GB/s) | rH2D(GB/s) | rD2H(GB/s) | rH2H(GB/s) |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| 256B  | 0.339      | 0.335      | 0.344      | 0.335      | 0.316      | 0.325      | 0.325      | 0.325      |
| 512B  | 0.491      | 0.475      | 0.483      | 0.477      | 0.451      | 0.444      | 0.447      | 0.449      |
| 1K    | 0.605      | 0.593      | 0.604      | 0.601      | 0.566      | 0.557      | 0.558      | 0.560      |
| 2K    | 0.696      | 0.672      | 0.689      | 0.682      | 0.630      | 0.623      | 0.628      | 0.636      |
| 4K    | 0.743      | 0.724      | 0.719      | 0.735      | 0.664      | 0.663      | 0.673      | 0.680      |
| 8K    | 0.739      | 0.754      | 0.770      | 0.767      | 0.693      | 0.691      | 0.702      | 0.708      |
| 16K   | 0.804      | 0.737      | 0.759      | 0.791      | 0.683      | 0.689      | 0.713      | 0.715      |
| 32K   | 0.797      | 0.800      | 0.796      | 0.802      | 0.716      | 0.711      | 0.711      | 0.728      |
| 64K   | 0.820      | 0.806      | 0.810      | 0.813      | 0.776      | 0.759      | 0.791      | 0.773      |
| 128K  | 1.575      | 1.574      | 1.552      | 1.570      | 1.486      | 1.481      | 1.511      | 1.519      |
| 256K  | 2.978      | 2.958      | 2.888      | 2.928      | 2.815      | 2.780      | 2.839      | 2.872      |
| 512K  | 5.276      | 5.265      | 4.894      | 5.219      | 5.024      | 4.974      | 5.069      | 5.057      |
| 1M    | 8.733      | 8.454      | 8.386      | 8.207      | 8.336      | 8.176      | 8.286      | 8.133      |
| 2M    | 12.749     | 12.084     | 12.112     | 11.728     | 12.364     | 11.890     | 11.920     | 11.707     |
| 4M    | 16.844     | 15.229     | 15.478     | 14.581     | 16.222     | 15.312     | 15.322     | 14.735     |
| 8M    | 19.910     | 17.845     | 18.175     | 16.588     | 19.575     | 17.845     | 17.806     | 16.840     |
| 16M   | 21.869     | 19.332     | 19.878     | 18.231     | 21.775     | 19.589     | 19.321     | 18.224     |
| 32M   | 23.075     | 20.260     | 20.705     | 19.091     | 23.009     | 20.613     | 20.215     | 18.833     |
| 64M   | 23.775     | 20.731     | 21.207     | 19.253     | 23.736     | 21.174     | 20.721     | 19.302     |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
````

stderr

````text
[W1214 15:47:26.073677650 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:47:26.098008710 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:47:26.098546430 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:47:26.099962490 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:47:26.112509730 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:47:26.113782910 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:47:26.115395900 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:47:26.117148440 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.143 · bounded-branch-standalone-cross · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://192.168.41.150:45260 --nic tcp://192.168.41.143:45262 --result /mf-test/artifacts/bounded-branch-standalone-cross/result.json 
````

environment

````text
2026-12-14T15:50:54Z
mode=standalone topology=cross ip=192.168.41.143 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:52:34Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://192.168.41.150:45260
  Local NIC: tcp://192.168.41.143:45262
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
[benchmark] Waiting for 192.168.41.150. If you have not started it yet, run the same command on 192.168.41.150.

+-------+------------+------------+
| Block | D2rH(GB/s) | rH2D(GB/s) |
+-------+------------+------------+
| 256B  | 0.314      | 0.282      |
| 512B  | 0.444      | 0.386      |
| 1K    | 0.552      | 0.476      |
| 2K    | 0.617      | 0.505      |
| 4K    | 0.679      | 0.540      |
| 8K    | 0.713      | 0.560      |
| 16K   | 0.723      | 0.540      |
| 32K   | 0.733      | 0.567      |
| 64K   | 0.749      | 0.653      |
| 128K  | 1.442      | 1.294      |
| 256K  | 2.659      | 2.399      |
| 512K  | 4.804      | 4.347      |
| 1M    | 7.821      | 7.479      |
| 2M    | 11.545     | 11.478     |
| 4M    | 14.530     | 15.360     |
| 8M    | 16.955     | 18.617     |
| 16M   | 17.783     | 20.840     |
| 32M   | 18.657     | 22.181     |
| 64M   | 19.005     | 22.836     |
+-------+------------+------------+
````

stderr

````text
[W1214 15:51:35.773047030 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:51:35.782094720 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:51:35.804123560 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:51:35.816139530 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:51:35.817398180 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:51:35.828872750 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:51:35.857801630 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:51:35.894852880 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.143 · bounded-branch-standalone-local · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://127.0.0.1:45220 --nic tcp://127.0.0.1:45222 --result /mf-test/artifacts/bounded-branch-standalone-local/result.json 
````

environment

````text
2026-12-14T15:45:47Z
mode=standalone topology=local ip=192.168.41.143 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:46:50Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://127.0.0.1:45220
  Local NIC: tcp://127.0.0.1:45222
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================

+-------+------------+------------+
| Block | D2rH(GB/s) | rH2D(GB/s) |
+-------+------------+------------+
| 256B  | 0.334      | 0.338      |
| 512B  | 0.478      | 0.474      |
| 1K    | 0.598      | 0.597      |
| 2K    | 0.695      | 0.681      |
| 4K    | 0.779      | 0.739      |
| 8K    | 0.806      | 0.801      |
| 16K   | 0.806      | 0.786      |
| 32K   | 0.837      | 0.829      |
| 64K   | 0.834      | 0.839      |
| 128K  | 1.641      | 1.638      |
| 256K  | 3.074      | 3.046      |
| 512K  | 5.315      | 5.318      |
| 1M    | 8.322      | 8.334      |
| 2M    | 11.720     | 12.024     |
| 4M    | 14.056     | 15.023     |
| 8M    | 15.672     | 17.323     |
| 16M   | 16.489     | 18.979     |
| 32M   | 16.854     | 19.885     |
| 64M   | 17.217     | 20.412     |
+-------+------------+------------+
````

stderr

````text
[W1214 15:46:15.944455370 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:46:16.941781420 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:46:17.961214560 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:46:17.967828410 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:46:17.970951480 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:46:17.980771610 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:46:17.988822720 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:46:17.030888470 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.143 · bounded-master-in_process-cross · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://192.168.41.150:45250 --nic tcp://192.168.41.143:45252 --result /mf-test/artifacts/bounded-master-in_process-cross/result.json 
````

environment

````text
2026-12-14T15:49:54Z
mode=in_process topology=cross ip=192.168.41.143 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:50:47Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://192.168.41.150:45250
  Local NIC: tcp://192.168.41.143:45252
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================

+-------+------------+------------+------------+------------+
| Block | rD2D(GB/s) | rH2D(GB/s) | rD2H(GB/s) | rH2H(GB/s) |
+-------+------------+------------+------------+------------+
| 256B  | 0.054      | 0.052      | 0.230      | 0.229      |
| 512B  | 0.096      | 0.107      | 0.303      | 0.321      |
| 1K    | 0.166      | 0.188      | 0.377      | 0.409      |
| 2K    | 0.258      | 0.267      | 0.447      | 0.485      |
| 4K    | 0.367      | 0.348      | 0.491      | 0.537      |
| 8K    | 0.430      | 0.416      | 0.522      | 0.575      |
| 16K   | 0.453      | 0.441      | 0.538      | 0.582      |
| 32K   | 0.589      | 0.586      | 0.589      | 0.594      |
| 64K   | 0.646      | 0.634      | 0.671      | 0.679      |
| 128K  | 1.271      | 1.257      | 1.301      | 1.293      |
| 256K  | 2.445      | 2.446      | 2.488      | 2.415      |
| 512K  | 4.376      | 4.404      | 4.391      | 4.265      |
| 1M    | 7.580      | 7.285      | 7.468      | 7.254      |
| 2M    | 11.425     | 10.768     | 11.054     | 10.555     |
| 4M    | 15.568     | 13.489     | 14.239     | 13.016     |
| 8M    | 19.063     | 15.454     | 16.516     | 14.975     |
| 16M   | 21.445     | 16.555     | 17.964     | 15.915     |
| 32M   | 22.857     | 17.128     | 18.911     | 16.490     |
| 64M   | 23.643     | 17.430     | 19.324     | 16.751     |
+-------+------------+------------+------------+------------+
````

stderr

````text
[W1214 15:50:22.496664580 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:50:22.528314220 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:50:22.542809150 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:50:22.548772650 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:50:22.551709230 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:50:22.573959450 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:50:22.580782950 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:50:22.581181810 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.143 · bounded-master-in_process-local · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://127.0.0.1:45210 --nic tcp://127.0.0.1:45212 --result /mf-test/artifacts/bounded-master-in_process-local/result.json 
````

environment

````text
2026-12-14T15:44:51Z
mode=in_process topology=local ip=192.168.41.143 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:45:31Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rD, D2rH, H2rD, H2rH, rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://127.0.0.1:45210
  Local NIC: tcp://127.0.0.1:45212
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-14 15:45:29 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 4

+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| Block | D2rD(GB/s) | D2rH(GB/s) | H2rD(GB/s) | H2rH(GB/s) | rD2D(GB/s) | rH2D(GB/s) | rD2H(GB/s) | rH2H(GB/s) |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
| 256B  | 0.339      | 0.331      | 0.345      | 0.337      | 0.063      | 0.063      | 0.232      | 0.231      |
| 512B  | 0.475      | 0.460      | 0.484      | 0.482      | 0.114      | 0.114      | 0.342      | 0.333      |
| 1K    | 0.616      | 0.599      | 0.612      | 0.606      | 0.178      | 0.191      | 0.443      | 0.415      |
| 2K    | 0.684      | 0.692      | 0.696      | 0.689      | 0.298      | 0.293      | 0.529      | 0.532      |
| 4K    | 0.739      | 0.722      | 0.744      | 0.739      | 0.401      | 0.399      | 0.601      | 0.598      |
| 8K    | 0.779      | 0.764      | 0.781      | 0.763      | 0.489      | 0.484      | 0.632      | 0.636      |
| 16K   | 0.786      | 0.763      | 0.777      | 0.765      | 0.516      | 0.527      | 0.657      | 0.654      |
| 32K   | 0.800      | 0.790      | 0.772      | 0.790      | 0.736      | 0.719      | 0.740      | 0.716      |
| 64K   | 0.810      | 0.798      | 0.806      | 0.802      | 0.788      | 0.737      | 0.795      | 0.778      |
| 128K  | 1.569      | 1.538      | 1.531      | 1.541      | 1.535      | 1.495      | 1.538      | 1.500      |
| 256K  | 2.830      | 2.928      | 2.757      | 2.885      | 2.850      | 2.829      | 2.875      | 2.840      |
| 512K  | 5.280      | 5.215      | 4.772      | 5.066      | 5.182      | 5.050      | 5.141      | 5.017      |
| 1M    | 8.655      | 8.505      | 7.438      | 7.797      | 8.458      | 8.284      | 8.388      | 8.133      |
| 2M    | 12.838     | 12.150     | 10.634     | 10.128     | 12.600     | 11.733     | 12.081     | 11.462     |
| 4M    | 16.756     | 15.352     | 13.466     | 11.840     | 16.400     | 15.426     | 15.442     | 14.533     |
| 8M    | 19.652     | 17.555     | 16.045     | 12.751     | 19.699     | 18.034     | 17.899     | 16.515     |
| 16M   | 21.807     | 19.292     | 20.006     | 12.994     | 21.807     | 19.681     | 19.309     | 17.833     |
| 32M   | 23.097     | 20.081     | 20.971     | 13.223     | 23.057     | 20.663     | 20.148     | 18.607     |
| 64M   | 23.750     | 20.462     | 21.459     | 13.661     | 23.693     | 21.180     | 20.597     | 18.930     |
+-------+------------+------------+------------+------------+------------+------------+------------+------------+
````

stderr

````text
[W1214 15:45:12.391446860 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:45:13.306973230 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:45:13.332931410 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:45:13.386166780 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:45:13.409027450 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:45:13.450565310 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:45:13.460133530 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:45:13.467941600 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.143 · bounded-master-standalone-cross · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://192.168.41.150:45240 --nic tcp://192.168.41.143:45242 --result /mf-test/artifacts/bounded-master-standalone-cross/result.json 
````

environment

````text
2026-12-14T15:47:52Z
mode=standalone topology=cross ip=192.168.41.143 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:49:40Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://192.168.41.150:45240
  Local NIC: tcp://192.168.41.143:45242
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
[benchmark] Waiting for 192.168.41.150. If you have not started it yet, run the same command on 192.168.41.150.

+-------+------------+------------+
| Block | D2rH(GB/s) | rH2D(GB/s) |
+-------+------------+------------+
| 256B  | 0.321      | 0.058      |
| 512B  | 0.440      | 0.114      |
| 1K    | 0.551      | 0.175      |
| 2K    | 0.633      | 0.266      |
| 4K    | 0.678      | 0.352      |
| 8K    | 0.717      | 0.425      |
| 16K   | 0.722      | 0.455      |
| 32K   | 0.713      | 0.584      |
| 64K   | 0.727      | 0.653      |
| 128K  | 1.426      | 1.302      |
| 256K  | 2.708      | 2.432      |
| 512K  | 4.681      | 4.404      |
| 1M    | 7.799      | 7.541      |
| 2M    | 11.596     | 11.501     |
| 4M    | 14.952     | 15.384     |
| 8M    | 16.861     | 18.830     |
| 16M   | 18.036     | 20.931     |
| 32M   | 18.546     | 22.179     |
| 64M   | 18.845     | 22.828     |
+-------+------------+------------+
````

stderr

````text
[W1214 15:48:36.470542850 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:48:37.466102660 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:48:37.473823940 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:48:37.484174450 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:48:37.491187270 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:48:37.498852040 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:48:37.504862800 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:48:37.585298080 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.143 · bounded-master-standalone-local · exit 0</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://127.0.0.1:45200 --nic tcp://127.0.0.1:45202 --result /mf-test/artifacts/bounded-master-standalone-local/result.json 
````

environment

````text
2026-12-14T15:43:38Z
mode=standalone topology=local ip=192.168.41.143 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:44:33Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://127.0.0.1:45200
  Local NIC: tcp://127.0.0.1:45202
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (64K target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================

+-------+------------+------------+
| Block | D2rH(GB/s) | rH2D(GB/s) |
+-------+------------+------------+
| 256B  | 0.331      | 0.056      |
| 512B  | 0.470      | 0.104      |
| 1K    | 0.585      | 0.181      |
| 2K    | 0.662      | 0.282      |
| 4K    | 0.746      | 0.388      |
| 8K    | 0.804      | 0.474      |
| 16K   | 0.796      | 0.468      |
| 32K   | 0.831      | 0.824      |
| 64K   | 0.822      | 0.847      |
| 128K  | 1.638      | 1.592      |
| 256K  | 3.054      | 2.966      |
| 512K  | 4.974      | 5.272      |
| 1M    | 7.809      | 8.328      |
| 2M    | 11.376     | 11.914     |
| 4M    | 13.896     | 14.978     |
| 8M    | 15.565     | 17.384     |
| 16M   | 16.419     | 18.860     |
| 32M   | 16.812     | 19.884     |
| 64M   | 17.161     | 20.328     |
+-------+------------+------------+
````

stderr

````text
[W1214 15:44:01.524459790 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:44:01.555945340 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:44:01.556376240 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:44:01.569214670 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:44:01.573680570 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:44:01.573873350 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:44:01.622210840 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:44:01.662584260 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
````

</details>

<details><summary>.143 · performance-branch-in_process-cross · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://192.168.41.150:45050 --nic tcp://192.168.41.143:45052 --result /mf-test/artifacts/performance-branch-in_process-cross/result.json 
````

environment

````text
2026-12-14T15:33:21Z
mode=in_process topology=cross ip=192.168.41.143 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:34:35Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://192.168.41.150:45050
  Local NIC: tcp://192.168.41.143:45052
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
[benchmark] Waiting for 192.168.41.150. If you have not started it yet, run the same command on 192.168.41.150.
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1214 15:33:53.400065930 socket.cpp:207] [c10d] The hostname of the client socket cannot be retrieved. err=-3
[W1214 15:34:24.053190660 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:34:24.064706970 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:34:24.082205510 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:34:24.095549720 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:34:24.098784410 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:34:24.140421910 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:34:24.156851000 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:34:24.162150160 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-14 15:34:34,359 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=11 device=3 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:34:34,360 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=8 device=0 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:34:34,360 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=12 device=4 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:34:34,360 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=10 device=2 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:34:34,360 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=15 device=7 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:34:34,360 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=9 device=1 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:34:34,360 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=14 device=6 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:34:34,360 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=13 device=5 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=process exited with code 1
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=9 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=9 error=process exited with code 1
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=10 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=10 error=process exited with code 1
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=11 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=11 error=process exited with code 1
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=12 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=12 error=process exited with code 1
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=13 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=13 error=process exited with code 1
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=14 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=14 error=process exited with code 1
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=15 error=peer failed: rank=1: direction=D2rD block_size=256 peer=9: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:34:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=15 error=process exited with code 1
````

</details>

<details><summary>.143 · performance-branch-in_process-local · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://127.0.0.1:45010 --nic tcp://127.0.0.1:45012 --result /mf-test/artifacts/performance-branch-in_process-local/result.json 
````

environment

````text
2026-12-14T15:29:03Z
mode=in_process topology=local ip=192.168.41.143 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:29:36Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rD, D2rH, H2rD, H2rH, rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://127.0.0.1:45010
  Local NIC: tcp://127.0.0.1:45012
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 7 lAddr: 0x12c04211b400 rAddr: 0x1000001c0b1b400 size: 256 write: 1
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 7 lAddr: 0x12c04211b400 rAddr: 0x1000001c0b1b400 size: 256
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 45492, ret: 328100
2026-12-14 15:29:35 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 3 remoteRankId: 7 batchSize: 524288
2026-12-14 15:29:35 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 3 destRank: 7
2026-12-14 15:29:35 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 5 lAddr: 0x12c042017d00 rAddr: 0x100000140a17d00 size: 256 write: 1
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 5 lAddr: 0x12c042017d00 rAddr: 0x100000140a17d00 size: 256
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 41341, ret: 328100
2026-12-14 15:29:35 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 1 remoteRankId: 5 batchSize: 524288
2026-12-14 15:29:35 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 1 destRank: 5
2026-12-14 15:29:35 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 6 lAddr: 0x12c042068b00 rAddr: 0x100000180a68b00 size: 256 write: 1
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 6 lAddr: 0x12c042068b00 rAddr: 0x100000180a68b00 size: 256
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 42635, ret: 328100
2026-12-14 15:29:35 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 2 remoteRankId: 6 batchSize: 524288
2026-12-14 15:29:35 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 2 destRank: 6
2026-12-14 15:29:35 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 4 lAddr: 0x12c0420a2700 rAddr: 0x100000100aa2700 size: 256 write: 1
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 4 lAddr: 0x12c0420a2700 rAddr: 0x100000100aa2700 size: 256
2026-12-14 15:29:35 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 4
2026-12-14 15:29:35 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 43559, ret: 328100
2026-12-14 15:29:35 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 0 remoteRankId: 4 batchSize: 524288
2026-12-14 15:29:35 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 0 destRank: 4
2026-12-14 15:29:35 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-14 15:29:35 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 7
2026-12-14 15:29:35 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 7
2026-12-14 15:29:35 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 5
2026-12-14 15:29:35 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 3
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1214 15:29:29.599421490 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:29:30.536742630 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:29:30.544826370 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:29:30.553929140 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:29:30.554065530 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:29:30.556868730 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:29:30.583510450 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:29:30.584581950 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-14 15:29:35,727 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=3 error=direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:29:35,731 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=6 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:29:35,731 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=4 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:29:35,731 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=7 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:29:35,731 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=5 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:29:35,756 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=1 error=direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:29:35,801 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=2 error=direction=D2rD block_size=256 peer=6: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:29:35,819 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=0 error=direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rD block_size=256 peer=6: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=peer failed: rank=3: direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:29:36+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
````

</details>

<details><summary>.143 · performance-branch-standalone-cross · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://192.168.41.150:45040 --nic tcp://192.168.41.143:45042 --result /mf-test/artifacts/performance-branch-standalone-cross/result.json 
````

environment

````text
2026-12-14T15:32:02Z
mode=standalone topology=cross ip=192.168.41.143 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:33:12Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://192.168.41.150:45040
  Local NIC: tcp://192.168.41.143:45042
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1214 15:32:33.217336510 socket.cpp:207] [c10d] The hostname of the client socket cannot be retrieved. err=-3
[W1214 15:32:43.607703860 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:32:43.607775380 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:32:43.618518000 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:32:43.635902590 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:32:43.645404110 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:32:43.652742210 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:32:43.657907480 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:32:43.671063770 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-14 15:33:10,483 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=10 device=0 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:33:10,483 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=14 device=4 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:33:10,483 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=17 device=7 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:33:10,484 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=16 device=6 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:33:10,484 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=11 device=1 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:33:10,484 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=9 device=Provider error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:33:10,485 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=13 device=3 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:33:10,485 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=15 device=5 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:33:10,485 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=12 device=2 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=9 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=9 error=process exited with code 1
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=10 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=10 error=process exited with code 1
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=11 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=11 error=process exited with code 1
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=12 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=12 error=process exited with code 1
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=13 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=13 error=process exited with code 1
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=14 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=14 error=process exited with code 1
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=15 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=15 error=process exited with code 1
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=16 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=16 error=process exited with code 1
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=17 error=peer failed: rank=7: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:33:11+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=17 error=process exited with code 1
````

</details>

<details><summary>.143 · performance-branch-standalone-local · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://127.0.0.1:45000 --nic tcp://127.0.0.1:45002 --result /mf-test/artifacts/performance-branch-standalone-local/result.json 
````

environment

````text
2026-12-14T15:28:09Z
mode=standalone topology=local ip=192.168.41.143 version=branch
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:28:35Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://127.0.0.1:45000
  Local NIC: tcp://127.0.0.1:45002
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-14 15:28:33 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=7 write=1 ret=328100
2026-12-14 15:28:33 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=50142
2026-12-14 15:28:33 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 8 remoteRankId: 0 batchSize: 524288
2026-12-14 15:28:33 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 8 destRank: 0
2026-12-14 15:28:33 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:28:33 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=6 write=1 ret=328100
2026-12-14 15:28:33 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=41496
2026-12-14 15:28:33 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=1 write=1 ret=328100
2026-12-14 15:28:33 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=51386
2026-12-14 15:28:33 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 2 remoteRankId: 0 batchSize: 524288
2026-12-14 15:28:33 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 2 destRank: 0
2026-12-14 15:28:33 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:28:33 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=0 write=1 ret=328100
2026-12-14 15:28:33 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=49403
2026-12-14 15:28:33 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 1 remoteRankId: 0 batchSize: 524288
2026-12-14 15:28:33 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 1 destRank: 0
2026-12-14 15:28:33 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:28:33 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=4 write=1 ret=328100
2026-12-14 15:28:33 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=47311
2026-12-14 15:28:33 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 5 remoteRankId: 0 batchSize: 524288
2026-12-14 15:28:33 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 5 destRank: 0
2026-12-14 15:28:33 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:28:33 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=5 write=1 ret=328100
2026-12-14 15:28:33 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=51155
2026-12-14 15:28:33 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=3 write=1 ret=328100
2026-12-14 15:28:33 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=46046
2026-12-14 15:28:33 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 4 remoteRankId: 0 batchSize: 524288
2026-12-14 15:28:33 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 4 destRank: 0
2026-12-14 15:28:33 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:28:33 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=2 write=1 ret=328100
2026-12-14 15:28:33 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=54352
2026-12-14 15:28:33 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 6 remoteRankId: 0 batchSize: 524288
2026-12-14 15:28:33 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 6 destRank: 0
2026-12-14 15:28:33 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:28:33 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 3 remoteRankId: 0 batchSize: 524288
2026-12-14 15:28:33 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 3 destRank: 0
2026-12-14 15:28:33 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:28:33 ERROR [HYBM hybm_data_op_device_rdma.cpp:1078 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 7 remoteRankId: 0 batchSize: 524288
2026-12-14 15:28:33 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 7 destRank: 0
2026-12-14 15:28:33 ERROR [HYBM hybm_entity_default.cpp:1598 BatchCopyData] remote batch data copy failed, ret: -1
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1214 15:28:27.202809670 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:28:28.221601110 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:28:28.227525620 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:28:28.233902520 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:28:28.245733340 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:28:28.246465170 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:28:28.295356500 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:28:28.298847740 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-14 15:28:33,556 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=8 device=7 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:28:33,558 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=Provider error=peer failed: rank=8: direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:28:33,610 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=1 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:28:33,625 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=0 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:28:33,628 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=4 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:28:33,633 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=3 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:28:33,639 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=5 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:28:33,640 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=2 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:28:33,663 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=6 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=peer failed: rank=8: direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:28:34+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=process exited with code 1
````

</details>

<details><summary>.143 · performance-master-in_process-cross · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://192.168.41.150:45030 --nic tcp://192.168.41.143:45032 --result /mf-test/artifacts/performance-master-in_process-cross/result.json 
````

environment

````text
2026-12-14T15:30:51Z
mode=in_process topology=cross ip=192.168.41.143 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:31:49Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://192.168.41.150:45030
  Local NIC: tcp://192.168.41.143:45032
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
[benchmark] Waiting for 192.168.41.150. If you have not started it yet, run the same command on 192.168.41.150.
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1214 15:31:39.052637720 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:31:39.101669730 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:31:39.105980550 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:31:39.110927350 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:31:39.124598430 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:31:39.133482150 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:31:39.146247590 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:31:39.270339450 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-14 15:31:48,778 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=12 device=4 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:31:48,778 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=11 device=3 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:31:48,778 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=13 device=5 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:31:48,778 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=8 device=0 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:31:48,778 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=10 device=2 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:31:48,779 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=15 device=7 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:31:48,779 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=9 device=1 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:31:48,779 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=14 device=6 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=process exited with code 1
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=9 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=9 error=process exited with code 1
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=10 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=10 error=process exited with code 1
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=11 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=11 error=process exited with code 1
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=12 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=12 error=process exited with code 1
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=13 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=13 error=process exited with code 1
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=14 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=14 error=process exited with code 1
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=15 error=peer failed: rank=2: direction=D2rD block_size=256 peer=10: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:31:49+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=15 error=process exited with code 1
````

</details>

<details><summary>.143 · performance-master-in_process-local · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode in_process --protocol device_rdma --ip tcp://127.0.0.1:44990 --nic tcp://127.0.0.1:44992 --result /mf-test/artifacts/performance-master-in_process-local/result.json 
````

environment

````text
2026-12-14T15:27:28Z
mode=in_process topology=local ip=192.168.41.143 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:27:52Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rD, D2rH, H2rD, H2rH, rD2D, rH2D, rD2H, rH2H
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Config store: tcp://127.0.0.1:44990
  Local NIC: tcp://127.0.0.1:44992
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
  HBM per rank: 1G
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 5 lAddr: 0x12c042049900 rAddr: 0x100000140a49900 size: 256 write: 1
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 5 lAddr: 0x12c042049900 rAddr: 0x100000140a49900 size: 256
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 42137, ret: 328100
2026-12-14 15:27:50 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 1 remoteRankId: 5 batchSize: 524288
2026-12-14 15:27:50 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 1 destRank: 5
2026-12-14 15:27:50 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 6 lAddr: 0x12c042093200 rAddr: 0x100000180a93200 size: 256 write: 1
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 6 lAddr: 0x12c042093200 rAddr: 0x100000180a93200 size: 256
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 43314, ret: 328100
2026-12-14 15:27:50 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 2 remoteRankId: 6 batchSize: 524288
2026-12-14 15:27:50 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 2 destRank: 6
2026-12-14 15:27:50 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 4 lAddr: 0x12c04203bb00 rAddr: 0x100000100a3bb00 size: 256 write: 1
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 4 lAddr: 0x12c04203bb00 rAddr: 0x100000100a3bb00 size: 256
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 41915, ret: 328100
2026-12-14 15:27:50 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 0 remoteRankId: 4 batchSize: 524288
2026-12-14 15:27:50 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 0 destRank: 4
2026-12-14 15:27:50 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.cpp:837 RemoteIO] RaSendWrV2 failed, ret: 328100 rankId: 7 lAddr: 0x12c042046d00 rAddr: 0x1000001c0a46d00 size: 256 write: 1
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.cpp:510 WriteRemoteAsync] WriteRemoteAsync() failed, ret: 328100 rankId: 7 lAddr: 0x12c042046d00 rAddr: 0x1000001c0a46d00 size: 256
2026-12-14 15:27:50 ERROR [HYBM device_rdma_transport_manager.h:98 WriteRemoteBatchAsync] WriteRemoteBatchAsync failed at index 42093, ret: 328100
2026-12-14 15:27:50 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: 328100 localRankId: 3 remoteRankId: 7 batchSize: 524288
2026-12-14 15:27:50 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: 328100 srcRank: 3 destRank: 7
2026-12-14 15:27:50 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] local batch data copy failed, ret: 328100
2026-12-14 15:27:50 ERROR [SMEM smem_tcp_config_store_server.cpp:2154 SendControlToRank] SendControlToRank: no link for rankId: 7
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1214 15:27:45.402661050 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:45.403379670 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:46.372200240 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:46.396204830 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:46.396684730 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:46.402255640 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:46.404891790 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:46.416722570 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-14 15:27:50,882 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=1 error=direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:27:50,883 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=5 error=peer failed: rank=1: direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:27:50,883 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=4 error=peer failed: rank=1: direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:27:50,884 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=2 error=direction=D2rD block_size=256 peer=6: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:27:50,884 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=6 error=peer failed: rank=1: direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:27:50,883 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=7 error=peer failed: rank=1: direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:27:50,905 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=3 error=direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14 15:27:50,907 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=0 error=direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=direction=D2rD block_size=256 peer=4: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rD block_size=256 peer=6: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rD block_size=256 peer=7: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=peer failed: rank=1: direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=peer failed: rank=1: direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=peer failed: rank=1: direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=peer failed: rank=1: direction=D2rD block_size=256 peer=5: warmup copy_data_batch failed, ret=328100, detail=
2026-12-14T15:27:51+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
````

</details>

<details><summary>.143 · performance-master-standalone-cross · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://192.168.41.150:45020 --nic tcp://192.168.41.143:45022 --result /mf-test/artifacts/performance-master-standalone-cross/result.json 
````

environment

````text
2026-12-14T15:29:49Z
mode=standalone topology=cross ip=192.168.41.143 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:30:41Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions (initiated here): D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://192.168.41.150:45020
  Local NIC: tcp://192.168.41.143:45022
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1214 15:30:14.433373680 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:30:14.439129130 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:30:14.457775490 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:30:14.464095400 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:30:14.467645410 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:30:14.467790210 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:30:14.471970940 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:30:14.474593300 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-14 15:30:39,830 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=9 device=Provider error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:30:39,830 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=13 device=3 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:30:39,830 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=14 device=4 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:30:39,830 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=17 device=7 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:30:39,831 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=12 device=2 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:30:39,831 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=15 device=5 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:30:39,832 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=10 device=0 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:30:39,832 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=11 device=1 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:30:39,832 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=16 device=6 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=9 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=9 error=process exited with code 1
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=10 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=10 error=process exited with code 1
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=11 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=11 error=process exited with code 1
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=12 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=12 error=process exited with code 1
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=13 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=13 error=process exited with code 1
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=14 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=14 error=process exited with code 1
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=15 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=15 error=process exited with code 1
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=16 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=16 error=process exited with code 1
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=17 error=peer failed: rank=4: direction=D2rH block_size=256 peer=9: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:30:40+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=17 error=process exited with code 1
````

</details>

<details><summary>.143 · performance-master-standalone-local · exit 1</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://127.0.0.1:44980 --nic tcp://127.0.0.1:44982 --result /mf-test/artifacts/performance-master-standalone-local/result.json 
````

environment

````text
2026-12-14T15:26:37Z
mode=standalone topology=local ip=192.168.41.143 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:27:09Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://127.0.0.1:44980
  Local NIC: tcp://127.0.0.1:44982
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
2026-12-14 15:27:07 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=4 write=1 ret=328100
2026-12-14 15:27:07 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=41224
2026-12-14 15:27:07 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=2 write=1 ret=328100
2026-12-14 15:27:07 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=50591
2026-12-14 15:27:07 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 3 remoteRankId: 0 batchSize: 524288
2026-12-14 15:27:07 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 3 destRank: 0
2026-12-14 15:27:07 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:27:07 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=7 write=1 ret=328100
2026-12-14 15:27:07 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=50715
2026-12-14 15:27:07 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 8 remoteRankId: 0 batchSize: 524288
2026-12-14 15:27:07 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 8 destRank: 0
2026-12-14 15:27:07 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:27:07 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=0 write=1 ret=328100
2026-12-14 15:27:07 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=56286
2026-12-14 15:27:07 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 1 remoteRankId: 0 batchSize: 524288
2026-12-14 15:27:07 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 1 destRank: 0
2026-12-14 15:27:07 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:27:07 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=3 write=1 ret=328100
2026-12-14 15:27:07 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=51300
2026-12-14 15:27:07 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 4 remoteRankId: 0 batchSize: 524288
2026-12-14 15:27:07 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 4 destRank: 0
2026-12-14 15:27:07 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:27:07 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=5 write=1 ret=328100
2026-12-14 15:27:07 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=47569
2026-12-14 15:27:07 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 5 remoteRankId: 0 batchSize: 524288
2026-12-14 15:27:07 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 5 destRank: 0
2026-12-14 15:27:07 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:27:07 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 6 remoteRankId: 0 batchSize: 524288
2026-12-14 15:27:07 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 6 destRank: 0
2026-12-14 15:27:07 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:27:07 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=1 write=1 ret=328100
2026-12-14 15:27:07 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=53397
2026-12-14 15:27:07 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 2 remoteRankId: 0 batchSize: 524288
2026-12-14 15:27:07 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 2 destRank: 0
2026-12-14 15:27:07 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
2026-12-14 15:27:07 ERROR [HYBM rdma_provider_device.cpp:676 SubmitTransfer] provider RaTypicalSendWr failed, phyId=6 write=1 ret=328100
2026-12-14 15:27:07 ERROR [HYBM rdma_proxy_transport_manager.cpp:1168 RemoteBatchIO] provider batch submit failed, rank=0 index=51135
2026-12-14 15:27:07 ERROR [HYBM hybm_data_op_device_rdma.cpp:1082 BatchCopyWrite] Failed to batch write, ret: -1 localRankId: 7 remoteRankId: 0 batchSize: 524288
2026-12-14 15:27:07 ERROR [HYBM hybm_compose_data_op.cpp:319 BatchDataCopyByGroup] data batch copy failed, ret: -1 srcRank: 7 destRank: 0
2026-12-14 15:27:07 ERROR [HYBM hybm_entity_default.cpp:1585 BatchCopyData] remote batch data copy failed, ret: -1
[benchmark] FAILED: initialization, transfer, verification or cleanup failed.
````

stderr

````text
[W1214 15:26:52.285575080 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:26:53.405363600 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:02.448494720 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:02.486852930 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:02.513009170 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:02.522210640 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:02.540444600 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:27:02.683315270 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
2026-12-14 15:27:07,622 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=3 device=2 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:27:07,624 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=0 device=Provider error=peer failed: rank=3: direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:27:07,633 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=8 device=7 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:27:07,637 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=1 device=0 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:27:07,647 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=4 device=3 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:27:07,649 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=6 device=5 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:27:07,650 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=5 device=4 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:27:07,655 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=2 device=1 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14 15:27:07,676 ERROR memfabric_hybrid.benchmark.bm.pairwise: benchmark rank failed: rank=7 device=6 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=peer failed: rank=3: direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=0 error=process exited with code 1
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=1 error=process exited with code 1
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=2 error=process exited with code 1
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=3 error=process exited with code 1
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=4 error=process exited with code 1
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=5 error=process exited with code 1
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=6 error=process exited with code 1
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=7 error=process exited with code 1
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=direction=D2rH block_size=256 peer=0: warmup copy_data_batch failed, ret=-1, detail=
2026-12-14T15:27:08+0000 ERROR memfabric_hybrid.benchmark.common.runtime: benchmark failed: rank=8 error=process exited with code 1
````

</details>

<details><summary>.143 · retry-master-standalone-local · exit 143</summary>

command

````text
mfcli benchmark --device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --direction all --deployment-mode standalone --protocol device_rdma --ip tcp://127.0.0.1:45100 --nic tcp://127.0.0.1:45102 --result /mf-test/artifacts/retry-master-standalone-local/result.json 
````

environment

````text
2026-12-14T15:34:54Z
mode=standalone topology=local ip=192.168.41.143 version=master
MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128 MF_HYBM_ENABLE_4K_PAGE=1
2026-12-14T15:43:10Z
````

stdout

````text

========================================================================================
[benchmark] Starting BM benchmark
  Protocol: device_rdma
  Directions: D2rH, rH2D
  NPU cards (physical): 0, 1, 2, 3, 4, 5, 6, 7
  Local Providers: 1
  Local Proxies: 8
  DRAM per Provider: 4G
  Config store: tcp://127.0.0.1:45100
  Local NIC: tcp://127.0.0.1:45102
  Block size: 256B, 512B, 1K, 2K, 4K, 8K, 16K, 32K, 64K, 128K, 256K, 512K, 1M, 2M, 4M, 8M, 16M, 32M, 64M
  Batch size: auto (128M target per copy, at least 1 block)
  Copy count: 100
  Warmup count: 5
[benchmark] Initializing workers, memory pools and connections...
========================================================================================
````

stderr

````text
[W1214 15:35:11.915190160 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:35:13.974341120 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:35:13.981632130 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:35:13.012285840 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:35:13.015607610 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:35:13.016458500 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:35:13.055652810 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
[W1214 15:35:13.107844960 NPUCachingAllocator.cpp:204] Warning: The current CANN and HDK(driver) versions require processing for 32 padding size, with memory allocation. (function operator())
/usr/local/python3.12.16/lib/python3.12/multiprocessing/resource_tracker.py:279: UserWarning: resource_tracker: There appear to be 8 leaked semaphore objects to clean up at shutdown
  warnings.warn('resource_tracker: There appear to be %d '
````

</details>
