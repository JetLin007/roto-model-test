cd e:\workspace\Model_Test\coffee_machine_test

# 查询机器状态
python cli.py --port COM3 status

# 查询饮品列表 / 料盒列表
python cli.py --port COM3 products
python cli.py --port COM3 canisters

# 制作饮品（意式浓缩，咖啡110%浓度，水120%）
python cli.py --port COM3 make --product-id 103 --recipe "意式浓缩" --option 170=110 --option 0=120

# 查询订单结果
python cli.py --port COM3 query-order 202504292118050000054824

# 持续监听事件（自动心跳）
python cli.py --port COM3 listen