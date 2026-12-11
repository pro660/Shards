import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;
import javax.management.Attribute;
import javax.management.ObjectName;
import javax.management.remote.JMXConnectorFactory;
import javax.management.remote.JMXServiceURL;
import com.sun.tools.attach.VirtualMachine;

class MeasureShardPools {
    public static void main(String[] args) throws Exception {
        String address;
        var vm = VirtualMachine.attach(args[0]);
        try {
            address = vm.startLocalManagementAgent();
        } finally {
            vm.detach();
        }

        try (var connector = JMXConnectorFactory.connect(new JMXServiceURL(address));
             var writer = Files.newBufferedWriter(Path.of(args[1]))) {
            var server = connector.getMBeanServerConnection();
            var pools = server.queryNames(new ObjectName("com.zaxxer.hikari:type=Pool (*)"), null);
            if (pools.size() != 4) {
                throw new IllegalStateException("Expected the initialized metadata, A, B and C pools.");
            }
            writer.write("utc,pool,active,idle,pending,poolMax\n");
            while (true) {
                var stamp = Instant.now();
                for (var pool : pools) {
                    var type = pool.getKeyProperty("type");
                    String name = type.substring(6, type.length() - 1);
                    var config = new ObjectName("com.zaxxer.hikari:type=PoolConfig (" + name + ")");
                    Map<String, Object> counters = server.getAttributes(pool,
                            new String[]{"ActiveConnections", "IdleConnections", "ThreadsAwaitingConnection"})
                            .asList().stream().collect(Collectors.toMap(Attribute::getName, Attribute::getValue));
                    var row = List.of(stamp, name, counters.get("ActiveConnections"), counters.get("IdleConnections"),
                            counters.get("ThreadsAwaitingConnection"), server.getAttribute(config, "MaximumPoolSize"));
                    writer.write(row.stream().map(Object::toString).collect(Collectors.joining(",")));
                    writer.newLine();
                }
                writer.flush();
                Thread.sleep(250);
            }
        }
    }
}
